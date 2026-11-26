"""On-demand live HLS restream per channel (/live/{channel}/index.m3u8), stopped when idle.

Uses the channel's primary source with fallbacks; output is copy-remuxed HLS on the cache volume.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import events
from .config import Settings
from .db import session_scope
from .discovery import ordered_sources, record_failure
from .models import Source
from .netpolicy import PolicyError
from .probe import input_args, limit_child

IDLE_STOP_S = 60
SEGMENT_RE = re.compile(r"^seg-\d{1,9}\.ts$")


class LiveManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.procs: dict[str, tuple[subprocess.Popen, int]] = {}
        self.last_access: dict[str, float] = {}
        self.lock = threading.Lock()

    def dir_for(self, channel_id: str) -> Path:
        return self.settings.live_dir / channel_id

    def ensure(self, channel_id: str, wait_s: float = 20.0) -> Path:
        """Start (or reuse) the restream and wait for the first playlist. Raises LookupError/RuntimeError."""
        self.last_access[channel_id] = time.monotonic()
        playlist = self.dir_for(channel_id) / "index.m3u8"
        with self.lock:
            cur = self.procs.get(channel_id)
            if cur and cur[0].poll() is None:
                pass
            else:
                if len([p for p, _ in self.procs.values() if p.poll() is None]) >= self.settings.max_concurrent_live:
                    raise RuntimeError("max concurrent live channels reached")
                self._start(channel_id)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline:
            if playlist.exists() and "#EXTINF" in playlist.read_text(errors="replace"):
                return playlist
            proc = self.procs.get(channel_id)
            if proc and proc[0].poll() is not None:
                with session_scope() as db:
                    src = db.get(Source, proc[1])
                    if src:
                        record_failure(db, self.settings, src, "live restream failed")
                with self.lock:
                    self._start(channel_id)  # failover to the next source
            time.sleep(0.3)
        raise RuntimeError("live stream did not start in time")

    def _start(self, channel_id: str) -> None:
        with session_scope() as db:
            srcs = ordered_sources(db, channel_id)
            if not srcs:
                raise LookupError("no working source for channel")
            choices = [(s.id, s.type, s.url, dict(s.config or {})) for s in srcs]
        d = self.dir_for(channel_id)
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)
        last_err: Exception | None = None
        for sid, stype, url, cfg in choices:
            try:
                args_in = input_args(stype, url, self.settings, cfg)
            except PolicyError as e:
                last_err = e
                continue
            cmd = [
                shutil.which("ffmpeg") or "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                *args_in,
                "-map",
                "0:v?",
                "-map",
                "0:a?",
                "-c",
                "copy",
                "-f",
                "hls",
                "-hls_time",
                "4",
                "-hls_list_size",
                "8",
                "-hls_flags",
                "delete_segments+omit_endlist+independent_segments",
                "-hls_segment_filename",
                str(d / "seg-%d.ts"),
                str(d / "index.m3u8"),
            ]
            self.procs[channel_id] = (
                subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    preexec_fn=limit_child,
                ),
                sid,
            )
            events.emit("live.started", channel_id=channel_id, source_id=sid)
            return
        raise LookupError(f"no usable source: {last_err}")

    def segment(self, channel_id: str, name: str) -> Path:
        if not SEGMENT_RE.match(name):
            raise LookupError("bad segment name")
        self.last_access[channel_id] = time.monotonic()
        p = self.dir_for(channel_id) / name
        if not p.exists():
            raise LookupError("segment gone")
        return p

    def reap(self) -> None:
        now = time.monotonic()
        with self.lock:
            for cid, (proc, _) in list(self.procs.items()):
                if proc.poll() is not None or now - self.last_access.get(cid, 0) > IDLE_STOP_S:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                    self.procs.pop(cid, None)
                    shutil.rmtree(self.dir_for(cid), ignore_errors=True)
                    events.emit("live.stopped", channel_id=cid)

    def active(self) -> list[str]:
        return [c for c, (p, _) in self.procs.items() if p.poll() is None]

    def shutdown(self) -> None:
        self.last_access.clear()
        self.reap()


def rewrite_playlist(text: str, token: str | None) -> str:
    """Append the viewer token to segment lines so players without headers (Jellyfin M3U tuner) can follow."""
    if not token:
        return text
    out = []
    for line in text.splitlines():
        if line and not line.startswith("#") and SEGMENT_RE.match(line.strip()):
            line = f"{line.strip()}?token={token}"
        out.append(line)
    return "\n".join(out) + "\n"
