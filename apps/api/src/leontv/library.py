"""Jellyfin-bibliotheekindeling en NFO-bestanden voor opnames."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree

_EXT_RE = re.compile(r"^[a-z0-9]{1,5}$")
_XML10_BAD_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UNSAFE_RE = re.compile(r'[\\/:*?"<>|]')
_PARTIAL_NOTE = "(Gedeeltelijke opname.)"


@dataclass
class EpisodePaths:
    dir: Path  # map van het seizoen
    video: Path
    nfo: Path  # zelfde naam als video, extensie .nfo
    thumb: Path  # zelfde stam + "-thumb.jpg"
    show_dir: Path


def safe_name(value: str, max_len: int = 120) -> str:
    value = _UNSAFE_RE.sub(" ", value)
    value = "".join(" " if (ord(c) < 32 or ord(c) == 127) else c for c in value)
    value = re.sub(r"\s+", " ", value).strip(" .")[:max_len].strip(" .")
    if value in ("", ".", ".."):
        return "Onbekend"
    return value


def episode_paths(
    root: Path, show_title: str, start_local: datetime, title: str, ext: str
) -> EpisodePaths:
    if not _EXT_RE.fullmatch(ext):
        raise ValueError(f"ongeldige extensie: {ext!r}")
    show = safe_name(show_title)
    show_dir = (root / show).resolve()
    season_dir = (show_dir / f"Season {start_local.year}").resolve()
    filename = f"{show} - {start_local:%Y-%m-%d %H%M} - {safe_name(title)}.{ext}"
    video = (season_dir / filename).resolve()
    nfo = video.with_suffix(".nfo")
    thumb = video.with_name(f"{video.stem}-thumb.jpg")
    base = root.resolve()
    for path in (show_dir, season_dir, video, nfo, thumb):
        if not path.is_relative_to(base):
            raise ValueError(f"pad valt buiten root: {path}")
    return EpisodePaths(dir=season_dir, video=video, nfo=nfo, thumb=thumb, show_dir=show_dir)


def season_episode(start_local: datetime) -> tuple[int, int]:
    return (
        start_local.year,
        int(
            f"{start_local.month:02d}{start_local.day:02d}"
            f"{start_local.hour:02d}{start_local.minute:02d}"
        ),
    )


def _add(parent: ElementTree.Element, tag: str, text: str) -> ElementTree.Element:
    el = ElementTree.SubElement(parent, tag)
    # XML 1.0 staat geen controltekens toe behalve tab, newline en cr
    el.text = _XML10_BAD_RE.sub("", text)
    return el


def _atomic_write(path: Path, root: ElementTree.Element) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    ElementTree.ElementTree(root).write(tmp, encoding="utf-8", xml_declaration=True)
    os.replace(tmp, path)


def write_episode_nfo(
    path: Path,
    *,
    title: str,
    show_title: str,
    aired: datetime,
    plot: str | None,
    season: int,
    episode: int,
    unique_id: str,
    channel_name: str,
    runtime_minutes: int | None,
    genres: list[str],
    partial: bool = False,
) -> None:
    root = ElementTree.Element("episodedetails")
    _add(root, "title", title)
    _add(root, "showtitle", show_title)
    _add(root, "season", str(season))
    _add(root, "episode", str(episode))
    _add(root, "aired", aired.strftime("%Y-%m-%d"))
    plot_text = plot or ""
    if partial:
        plot_text = f"{plot_text} {_PARTIAL_NOTE}".strip()
    _add(root, "plot", plot_text)
    if runtime_minutes is not None:
        _add(root, "runtime", str(runtime_minutes))
    for genre in genres:
        _add(root, "genre", genre)
    _add(root, "studio", channel_name)
    uid = _add(root, "uniqueid", unique_id)
    uid.set("type", "leontv")
    uid.set("default", "true")
    if partial:
        _add(root, "tag", "gedeeltelijk")
    _atomic_write(path, root)


def write_tvshow_nfo(
    show_dir: Path, *, title: str, plot: str | None, genres: list[str], unique_id: str
) -> Path:
    nfo = show_dir / "tvshow.nfo"
    if nfo.exists():
        return nfo
    root = ElementTree.Element("tvshow")
    _add(root, "title", title)
    _add(root, "plot", plot or "")
    for genre in genres:
        _add(root, "genre", genre)
    uid = _add(root, "uniqueid", unique_id)
    uid.set("type", "leontv")
    _atomic_write(nfo, root)
    return nfo
