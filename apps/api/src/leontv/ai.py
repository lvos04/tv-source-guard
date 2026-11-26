"""Transcripts for search. Core works without AI: sidecar subtitles (.srt/.vtt) and uploaded text are used as-is;
speech-to-text only when the user configures a local OpenAI-compatible endpoint (ai.transcribe_url)."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import search
from .config import Settings
from .models import MediaFile
from .netpolicy import check_url
from .probe import limit_child

log = logging.getLogger("leontv.ai")
MAX_TRANSCRIPT = 2_000_000
_TIMING = re.compile(r"^(\d+|WEBVTT.*|\d\d:\d\d[:.,\d]* --> .*)$")


def subtitle_text(raw: str) -> str:
    """Plain text from SRT/VTT (drops counters, timings and tags)."""
    lines = [re.sub(r"<[^>]+>", "", ln).strip() for ln in raw.splitlines()]
    return "\n".join(ln for ln in lines if ln and not _TIMING.match(ln))[:MAX_TRANSCRIPT]


def attach_transcript(db: Session, mf: MediaFile, text: str) -> Path:
    path = Path(mf.path).with_suffix(".transcript.txt")
    path.write_text(text[:MAX_TRANSCRIPT], "utf-8")
    mf.transcript_path = str(path)
    search.index_media(db, mf)
    return path


def sidecar_transcript(db: Session, mf: MediaFile, original: Path) -> bool:
    for ext in (".srt", ".vtt", ".nl.srt"):
        sub = original.with_suffix(ext)
        if sub.is_file() and sub.stat().st_size < 20_000_000:
            attach_transcript(db, mf, subtitle_text(sub.read_text("utf-8", errors="replace")))
            return True
    return False


def transcribe_pending(settings: Settings, db: Session, limit: int = 1) -> int:
    """Optional STT for media without transcript (scheduler, one at a time)."""
    url = settings.ai.get("transcribe_url")
    if not url:
        return 0
    check_url(url, settings, {"http", "https"})
    done = 0
    for mf in db.scalars(
        select(MediaFile).where(MediaFile.status == "ready", MediaFile.transcript_path.is_(None)).limit(limit)
    ):
        wav = settings.tmp_dir / f"stt-{mf.id}.mp3"
        cmd = [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            mf.path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "32k",
            "-t",
            "14400",
            str(wav),
        ]
        try:
            subprocess.run(
                cmd,
                check=True,
                timeout=1800,
                capture_output=True,
                preexec_fn=limit_child,
                stdin=subprocess.DEVNULL,
            )
            headers = {}
            if settings.ai.get("api_key"):
                headers["Authorization"] = f"Bearer {settings.secret(settings.ai['api_key'])}"
            with wav.open("rb") as f:
                r = httpx.post(
                    url,
                    files={"file": (wav.name, f, "audio/mpeg")},
                    data={"model": settings.ai.get("transcribe_model", "whisper-1"), "language": "nl"},
                    headers=headers,
                    timeout=3600,
                    follow_redirects=False,
                )
            r.raise_for_status()
            attach_transcript(db, mf, str(r.json().get("text", "")))
            done += 1
        except (subprocess.SubprocessError, httpx.HTTPError, OSError, ValueError) as e:
            log.warning("transcription failed for media %s: %s", mf.id, e)
            mf.transcript_path = ""  # do not retry endlessly; set to NULL to retry
        finally:
            wav.unlink(missing_ok=True)
    return done
