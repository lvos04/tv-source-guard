"""Test helpers: synthetic live HLS streams (ffmpeg testsrc) served on 127.0.0.1, app client, XMLTV builder.

No external endpoints: every source is generated locally.
"""

from __future__ import annotations

import functools
import shutil
import subprocess
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from leontv.config import Settings, load_settings

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg/ffprobe not installed")


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class HlsServer:
    """Live HLS streams under http://127.0.0.1:<port>/<name>/index.m3u8, each fed by its own ffmpeg."""

    def __init__(self, root: Path):
        self.root = root
        self.procs: dict[str, subprocess.Popen] = {}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(root)))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}/index.m3u8"

    def start(self, name: str, size: str = "640x360") -> str:
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-re",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={size}:rate=25",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-g",
            "25",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            "-f",
            "hls",
            "-hls_time",
            "1",
            "-hls_list_size",
            "6",
            "-hls_flags",
            "delete_segments+omit_endlist",
            str(d / "index.m3u8"),
        ]
        self.procs[name] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL)
        deadline = time.time() + 20
        while time.time() < deadline:
            pl = d / "index.m3u8"
            if pl.exists() and pl.read_text().count("#EXTINF") >= 3:
                return self.url(name)
            time.sleep(0.2)
        raise RuntimeError(f"HLS stream {name} did not start")

    def stop(self, name: str) -> None:
        p = self.procs.pop(name, None)
        if p:
            p.kill()
            p.wait()
        shutil.rmtree(self.root / name, ignore_errors=True)  # source disappears completely (404)

    def close(self) -> None:
        for n in list(self.procs):
            self.stop(n)
        self.httpd.shutdown()


@pytest.fixture
def hls(tmp_path_factory):
    srv = HlsServer(tmp_path_factory.mktemp("hls"))
    yield srv
    srv.close()


def make_settings(root: Path) -> Settings:
    s = load_settings(root)
    s.recording_pre_padding_s = 0
    s.recording_post_padding_s = 0
    s.min_free_gb = 0
    s.probe_seconds = 2
    s.probe_timeout_seconds = 20
    s.enable_scheduler = False
    s.timezone = "Europe/Amsterdam"
    return s


@pytest.fixture
def settings(tmp_path) -> Settings:
    s = make_settings(tmp_path / "appdata")
    s.ensure_dirs()
    return s


def xmltv(programmes: list[tuple[str, str, datetime, datetime, str]], channels: dict[str, str]) -> bytes:
    """channels: {xmltv_id: display name}; programmes: (channel, title, start, stop, category)."""
    f = "%Y%m%d%H%M%S +0000"
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n<tv>']
    parts += [f'<channel id="{cid}"><display-name>{n}</display-name></channel>' for cid, n in channels.items()]
    for ch, title, start, stop, cat in programmes:
        parts.append(
            f'<programme channel="{ch}" start="{start.astimezone(UTC):{f}}" stop="{stop.astimezone(UTC):{f}}">'
            f'<title lang="nl">{title}</title><desc lang="nl">Synthetisch testprogramma {title}.</desc>'
            f'<category lang="nl">{cat}</category></programme>'
        )
    parts.append("</tv>")
    return "\n".join(parts).encode()


def now_utc() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def wait_for(fn, timeout: float = 90, interval: float = 1.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met within {timeout}s (last={last!r})")


__all__ = ["HAVE_FFMPEG", "HlsServer", "make_settings", "needs_ffmpeg", "now_utc", "timedelta", "wait_for", "xmltv"]
