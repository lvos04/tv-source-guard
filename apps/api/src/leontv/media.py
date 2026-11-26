"""Shared publish step for recordings AND imports: library layout, metadata, NFO, images, search index."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai, events, search
from .config import Settings
from .epg import get_show
from .library import episode_paths, season_episode, write_episode_nfo, write_tvshow_nfo
from .models import Channel, EpgProgram, MediaFile
from .probe import limit_child, probe_file

log = logging.getLogger("leontv.media")


def make_thumbnail(video: Path, out: Path, duration_s: float | None) -> bool:
    at = max(1.0, (duration_s or 10) * 0.1)
    tmp = out.with_suffix(".tmp.jpg")
    cmd = [
        shutil.which("ffmpeg") or "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-protocol_whitelist",
        "file",
        "-ss",
        f"{at:.1f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        "scale=640:-2",
        str(tmp),
    ]
    try:
        r = subprocess.run(
            cmd, capture_output=True, timeout=60, preexec_fn=limit_child, check=False, stdin=subprocess.DEVNULL
        )
    except subprocess.TimeoutExpired:
        return False
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
        os.replace(tmp, out)
        return True
    tmp.unlink(missing_ok=True)
    return False


def place(src: Path, dest: Path, move: bool) -> None:
    """Recordings are moved; imports are hard-linked (keeps torrents seeding) or copied across filesystems."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if move:
        shutil.move(str(src), dest)
        return
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def publish_media(
    db: Session,
    settings: Settings,
    src: Path,
    *,
    origin: str,
    channel_id: str | None,
    program: EpgProgram | None,
    title: str,
    start: datetime,
    move: bool,
    completeness: str = "complete",
    show_title: str | None = None,
    extra: dict[str, Any] | None = None,
) -> MediaFile:
    tz = ZoneInfo(settings.timezone)
    ch = db.get(Channel, channel_id) if channel_id else None
    show_name = show_title or (program.title if program else None) or title or "Onbekend"
    start_local = start.astimezone(tz)
    paths = episode_paths(
        settings.recordings_dir, show_name, start_local, title or show_name, src.suffix.lstrip(".").lower() or "mkv"
    )
    if paths.video.exists():
        raise FileExistsError(f"target exists: {paths.video.name}")
    place(src, paths.video, move)
    info: dict[str, Any] = {}
    try:
        info = probe_file(paths.video)
    except Exception as e:
        log.warning("ffprobe failed for %s: %s", paths.video.name, e)
    season, episode = season_episode(start_local)
    show = get_show(db, show_name, {})
    plot = program.description if program else None
    genres = list(program.categories or []) if program else []
    write_episode_nfo(
        paths.nfo,
        title=title or show_name,
        show_title=show_name,
        aired=start_local,
        plot=plot,
        season=season,
        episode=episode,
        unique_id=f"{channel_id or 'import'}-{start_local:%Y%m%d-%H%M}",
        channel_name=ch.name if ch else "",
        runtime_minutes=int((info.get("duration_s") or 0) // 60) or None,
        genres=genres,
        partial=completeness == "partial",
    )
    write_tvshow_nfo(paths.show_dir, title=show_name, plot=show.description, genres=genres, unique_id=f"show-{show.id}")
    has_thumb = make_thumbnail(paths.video, paths.thumb, info.get("duration_s"))
    if has_thumb:
        for name in ("poster.jpg", "fanart.jpg"):  # show artwork once, from the first frame we have
            target = paths.show_dir / name
            if not target.exists():
                shutil.copy2(paths.thumb, target)
    mf = MediaFile(
        path=str(paths.video),
        origin=origin,
        size_bytes=paths.video.stat().st_size,
        duration_ms=int((info.get("duration_s") or 0) * 1000) or None,
        codec_video=info.get("video_codec"),
        codec_audio=info.get("audio_codec"),
        width=info.get("width") or None,
        height=info.get("height") or None,
        channel_id=channel_id,
        program_id=program.id if program else None,
        show_id=show.id,
        title=(title or show_name)[:300],
        show_title=show_name[:300],
        description=plot,
        air_date=start,
        topics=genres,
        nfo_path=str(paths.nfo),
        thumb_path=str(paths.thumb) if has_thumb else None,
        completeness=completeness,
        status="ready",
        **(extra or {}),
    )
    db.add(mf)
    db.flush()
    if not ai.sidecar_transcript(db, mf, src):  # imports may ship subtitles next to the video
        search.index_media(db, mf)
    events.inc("leon_tv_media_created_total")
    events.emit("media.created", media_id=mf.id, channel_id=channel_id, title=mf.title, completeness=completeness)
    return mf


def delete_media(db: Session, settings: Settings, mf: MediaFile) -> None:
    """Delete only files inside the recordings library."""
    root = settings.recordings_dir.resolve()
    for p in (mf.path, mf.nfo_path, mf.thumb_path, mf.transcript_path):
        if p and Path(p).resolve().is_relative_to(root):
            Path(p).unlink(missing_ok=True)
    mf.status = "deleted"
    search.remove_media(db, mf.id)
    events.emit("media.deleted", media_id=mf.id)


def media_by_path(db: Session, path: str) -> MediaFile | None:
    return db.scalar(select(MediaFile).where(MediaFile.path == path))
