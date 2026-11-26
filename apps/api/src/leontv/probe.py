"""FFprobe/FFmpeg input building and bounded stream probing."""

from __future__ import annotations

import json
import os
import re
import resource
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .config import Settings
from .netpolicy import REMOTE_PROTOCOLS, PolicyError, check_local_path, check_url

USER_AGENT = "LeonTV/0.1"
VIDEO_EXT = {".mkv", ".mp4", ".ts", ".m2ts", ".m4v", ".avi", ".mov", ".webm", ".mpg", ".mpeg"}
_DEVICE_RE = re.compile(r"^/dev/video\d{1,2}$")
_probe_slots: threading.Semaphore | None = None


def _slots(settings: Settings) -> threading.Semaphore:
    global _probe_slots
    if _probe_slots is None:
        _probe_slots = threading.Semaphore(max(1, settings.probe_concurrency))
    return _probe_slots


def limit_child() -> None:
    """preexec_fn: no core dumps, lower CPU priority for FFmpeg children (wall-clock caps via timeout)."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.nice(5)


def input_args(source_type: str, url: str, settings: Settings, config: dict[str, Any] | None = None) -> list[str]:
    """FFmpeg/FFprobe input arguments for a source. Raises PolicyError for disallowed input."""
    config = config or {}
    if source_type == "capture":
        dev = url.removeprefix("v4l2://")
        if not _DEVICE_RE.match(dev):
            raise PolicyError("capture device must be /dev/videoN")
        args = ["-f", "v4l2", "-i", dev]
        audio = config.get("audio_device")
        if audio:
            if not re.fullmatch(r"(hw|plughw):\d{1,2}(,\d{1,2})?", str(audio)):
                raise PolicyError("audio_device must look like hw:1,0")
            args += ["-f", "alsa", "-i", str(audio)]
        return args
    if source_type == "file":
        p = check_local_path(
            url.removeprefix("file://"), [settings.media_dir, settings.downloads_dir, settings.config_dir / "import"]
        )
        if p.suffix.lower() not in VIDEO_EXT:
            raise PolicyError("file source must be a video file")
        return ["-protocol_whitelist", "file", "-i", str(p)]
    check_url(url, settings)
    scheme = urlsplit(url).scheme.lower()
    args = ["-protocol_whitelist", REMOTE_PROTOCOLS]
    if scheme in {"http", "https"}:
        args += ["-rw_timeout", "15000000", "-user_agent", str(config.get("user_agent") or USER_AGENT)]
    if scheme == "rtsp":
        args += ["-rtsp_transport", "tcp", "-timeout", "15000000"]
    return [*args, "-i", url]


def run_limited(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, capture_output=True, timeout=timeout, preexec_fn=limit_child, check=False, stdin=subprocess.DEVNULL
    )


def ffprobe_json(args_in: list[str], timeout: float) -> dict[str, Any]:
    cmd = [
        shutil.which("ffprobe") or "ffprobe",
        "-v",
        "error",
        "-hide_banner",
        "-analyzeduration",
        "5000000",
        "-probesize",
        "5000000",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        *args_in,
    ]
    r = run_limited(cmd, timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or b"").decode(errors="replace")[-400:] or "ffprobe failed")
    return json.loads(r.stdout or b"{}")


def summarize(info: dict[str, Any]) -> dict[str, Any]:
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})
    dur = fmt.get("duration")
    return {
        "video": bool(v),
        "audio": bool(a),
        "video_codec": v.get("codec_name") if v else None,
        "audio_codec": a.get("codec_name") if a else None,
        "width": int(v.get("width") or 0) if v else 0,
        "height": int(v.get("height") or 0) if v else 0,
        "format": fmt.get("format_name"),
        "duration_s": float(dur) if dur not in (None, "N/A") else None,
        "bitrate_kbps": round(int(fmt["bit_rate"]) / 1000, 1) if str(fmt.get("bit_rate", "")).isdigit() else None,
    }


def probe_source(
    source_type: str, url: str, settings: Settings, config: dict | None = None, sample_seconds: float | None = None
) -> dict[str, Any]:
    """Probe = ffprobe (codecs, resolution, latency) + short FFmpeg read (bitrate, stability).

    Bounded by a global concurrency semaphore and hard timeouts. Never raises; returns {"ok": False, "error": ...}.
    """
    sample = float(sample_seconds if sample_seconds is not None else settings.probe_seconds)
    sample = min(max(sample, 1.0), 10.0)
    try:
        args_in = input_args(source_type, url, settings, config)
    except PolicyError as e:
        return {"ok": False, "error": f"policy: {e}"}
    with _slots(settings):
        t0 = time.monotonic()
        try:
            info = summarize(ffprobe_json(args_in, settings.probe_timeout_seconds))
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "probe timeout"}
        except (RuntimeError, ValueError) as e:
            return {"ok": False, "error": str(e)[:400]}
        latency_ms = round((time.monotonic() - t0) * 1000, 1)
        if not info["video"] and not info["audio"]:
            return {"ok": False, "error": "no audio/video streams", **info}
        read = _sample_read(args_in, sample, settings.probe_timeout_seconds + sample)
    stable = read.get("read_s", 0) >= sample * 0.8
    bitrate = read.get("bitrate_kbps") or info["bitrate_kbps"]
    return {
        "ok": True,
        **info,
        "latency_ms": latency_ms,
        "bitrate_kbps": bitrate,
        "stable": stable,
        "sample_s": sample,
        **{k: v for k, v in read.items() if k != "bitrate_kbps"},
    }


def _sample_read(args_in: list[str], seconds: float, timeout: float) -> dict[str, Any]:
    cmd = [
        shutil.which("ffmpeg") or "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "error",
        *args_in,
        "-t",
        f"{seconds:.1f}",
        "-map",
        "0",
        "-c",
        "copy",
        "-f",
        "null",
        "-",
        "-progress",
        "pipe:1",
    ]
    try:
        r = run_limited(cmd, timeout)
    except subprocess.TimeoutExpired:
        return {"read_s": 0.0, "read_error": "sample timeout"}
    prog: dict[str, str] = {}
    for line in (r.stdout or b"").decode(errors="replace").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            prog[k.strip()] = v.strip()
    out_us = prog.get("out_time_us") or prog.get("out_time_ms") or "0"
    read_s = int(out_us) / 1e6 if out_us.isdigit() else 0.0
    size = int(prog.get("total_size", "0")) if prog.get("total_size", "0").isdigit() else 0
    res: dict[str, Any] = {"read_s": round(read_s, 2)}
    if read_s > 0 and size > 0:
        res["bitrate_kbps"] = round(size * 8 / read_s / 1000, 1)
    if r.returncode != 0:
        res["read_error"] = (r.stderr or b"").decode(errors="replace")[-300:]
    return res


def probe_file(path: Path, timeout: float = 30.0) -> dict[str, Any]:
    return summarize(ffprobe_json(["-protocol_whitelist", "file", "-i", str(path)], timeout))
