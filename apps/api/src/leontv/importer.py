"""File acquisition route: NZB (SABnzbd), torrent/magnet (qBittorrent), local files -> same publish step.

Leon TV never configures the download clients (MediaGuard/MSO own that); it only adds jobs in its own category
and reads the result.
"""

from __future__ import annotations

import contextlib
import logging
import re
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import events
from .channels import compact, normalize
from .config import Settings
from .db import session_scope
from .downloaders import DownloadError, QbittorrentClient, SabnzbdClient
from .media import publish_media
from .models import Channel, EpgProgram, ImportJob
from .netpolicy import PolicyError, check_local_path
from .probe import VIDEO_EXT, probe_file

log = logging.getLogger("leontv.importer")
MIN_DURATION_S = 60
MAX_UPLOAD = 10 * 1024 * 1024
MAX_EXTRACT = 50 * 1024**3
_DATE_RES = [
    (re.compile(r"(20\d\d)[-._ ](\d\d)[-._ ](\d\d)"), ("y", "m", "d")),
    (re.compile(r"(\d\d)[-._ ](\d\d)[-._ ](20\d\d)"), ("d", "m", "y")),
]
_TIME_RE = re.compile(r"(?<!\d)([01]\d|2[0-3])[.:h]?([0-5]\d)(?!\d)")


def sab(settings: Settings) -> SabnzbdClient:
    c = settings.sabnzbd
    if not c.get("url"):
        raise PolicyError("SABnzbd is not configured (settings.yaml: sabnzbd.url / api_key)")
    return SabnzbdClient(c["url"], settings.secret(c.get("api_key")), c.get("category", "leontv"))


def qbit(settings: Settings) -> QbittorrentClient:
    c = settings.qbittorrent
    if not c.get("url"):
        raise PolicyError("qBittorrent is not configured (settings.yaml: qbittorrent.url / username / password)")
    return QbittorrentClient(
        c["url"],
        settings.secret(c.get("username", "")),
        settings.secret(c.get("password")),
        c.get("category", "leontv"),
        c.get("save_path"),
    )


def map_path(settings: Settings, client_cfg: dict[str, Any], path: str) -> Path:
    """Translate a path reported by a download client to our volume (path_map: {client_prefix: local_prefix})."""
    for remote, local in (client_cfg.get("path_map") or {}).items():
        if path.startswith(remote):
            path = local + path[len(remote) :]
            break
    return check_local_path(path, [settings.downloads_dir, settings.config_dir / "import"])


def create_job(
    db: Session,
    settings: Settings,
    kind: str,
    name: str,
    data: bytes | None = None,
    uri: str | None = None,
    path: str | None = None,
    channel_id: str | None = None,
) -> ImportJob:
    if data is not None and len(data) > MAX_UPLOAD:
        raise PolicyError("upload too large")
    job = ImportJob(kind=kind, name=re.sub(r"[^\w .()\[\]-]", "_", name)[:200] or kind, channel_id=channel_id)
    db.add(job)
    db.flush()
    try:
        if kind == "nzb":
            job.external_id, job.status = (
                sab(settings).add_nzb(job.name if job.name.endswith(".nzb") else job.name + ".nzb", data or b""),
                "downloading",
            )
        elif kind == "torrent":
            job.external_id, job.status = qbit(settings).add_torrent(job.name, data or b""), "downloading"
        elif kind == "magnet":
            job.external_id, job.status = qbit(settings).add_magnet(uri or ""), "downloading"
        elif kind == "file":
            job.path = str(check_local_path(path or "", [settings.downloads_dir, settings.config_dir / "import"]))
            job.status = "scanning"
        else:
            raise PolicyError("kind must be nzb|torrent|magnet|file")
    except (DownloadError, ValueError) as e:
        job.status, job.error = "failed", str(e)[:500]
    events.emit("import.created", import_id=job.id, kind=kind, status=job.status)
    return job


def poll_jobs(settings: Settings) -> int:
    """Poll download clients, then scan finished jobs. Called by the scheduler."""
    n = 0
    with session_scope() as db:
        jobs = list(db.scalars(select(ImportJob).where(ImportJob.status.in_(("downloading", "scanning")))))
        for job in jobs:
            if job.status == "downloading":
                try:
                    client, cfg = (
                        (sab(settings), settings.sabnzbd)
                        if job.kind == "nzb"
                        else (qbit(settings), settings.qbittorrent)
                    )
                    st = client.status(job.external_id or "")
                except (DownloadError, PolicyError) as e:
                    job.error = str(e)[:300]
                    continue
                job.progress = st.progress
                if st.state == "failed":
                    job.status, job.error = "failed", st.error or "download failed"
                elif st.state == "completed" and st.path:
                    try:
                        job.path, job.status = str(map_path(settings, cfg, st.path)), "scanning"
                    except PolicyError as e:
                        job.status, job.error = "failed", f"download path not reachable: {e}"
    for job_id in [j.id for j in jobs]:
        with session_scope() as db:
            job = db.get(ImportJob, job_id)
            if job.status == "scanning":
                scan_job(db, settings, job)
                n += 1
    return n


def find_videos(root: Path, settings: Settings) -> list[Path]:
    root = check_local_path(root, [settings.downloads_dir, settings.config_dir / "import"])
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    out = []
    for p in files:
        if p.suffix.lower() == ".zip":
            out += _extract_zip(p, settings)
        elif p.suffix.lower() in VIDEO_EXT and not p.is_symlink() and "sample" not in p.name.lower():
            out.append(p)
    return out


def _extract_zip(z: Path, settings: Settings) -> list[Path]:
    dest = z.with_suffix("")
    out = []
    with zipfile.ZipFile(z) as zf:
        total = sum(i.file_size for i in zf.infolist())
        if total > MAX_EXTRACT:
            raise PolicyError("archive too large")
        for info in zf.infolist():
            target = (dest / info.filename).resolve()
            if not target.is_relative_to(dest.resolve()) or info.is_dir():
                continue  # zip-slip
            if Path(info.filename).suffix.lower() in VIDEO_EXT:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    while chunk := src.read(1 << 20):
                        dst.write(chunk)
                out.append(target)
    return out


def guess_from_name(db: Session, settings: Settings, name: str) -> dict[str, Any]:
    """Channel, local date/time and title from a release/file name; then match an EPG programme."""
    n = normalize(name)
    res: dict[str, Any] = {}
    chans = list(db.scalars(select(Channel)))
    for ch in sorted(chans, key=lambda c: -len(c.name)):
        if any(
            re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", n)
            for a in {normalize(ch.name), *ch.aliases}
            if len(a) >= 3
        ):
            res["channel_id"] = ch.id
            break
    for rx, order in _DATE_RES:
        m = rx.search(name)
        if m:
            parts = dict(zip(order, m.groups(), strict=True))
            with contextlib.suppress(ValueError):
                res["date"] = datetime(int(parts["y"]), int(parts["m"]), int(parts["d"]))
            rest = name[m.end() :]
            t = _TIME_RE.search(rest[:8])
            if t:
                res["time"] = (int(t.group(1)), int(t.group(2)))
            res["title"] = re.sub(r"[._]+", " ", name[: m.start()]).strip(" -")
            break
    res.setdefault("title", re.sub(r"[._]+", " ", Path(name).stem).strip())
    if "date" in res:
        tz = ZoneInfo(settings.timezone)
        day_start = res["date"].replace(tzinfo=tz)
        q = select(EpgProgram).where(
            EpgProgram.start_time >= day_start.astimezone(UTC),
            EpgProgram.start_time < (day_start + timedelta(days=1)).astimezone(UTC),
        )
        if res.get("channel_id"):
            q = q.where(EpgProgram.channel_id == res["channel_id"])
        progs = list(db.scalars(q))
        if "time" in res:  # 1. exact channel + start time
            want = day_start.replace(hour=res["time"][0], minute=res["time"][1]).astimezone(UTC)
            hit = [p for p in progs if abs((p.start_time - want).total_seconds()) <= 300]
            if hit:
                res["program"] = hit[0]
        if "program" not in res and res.get("title"):  # 2./3. title match on that day
            t = compact(res["title"])
            hit = [p for p in progs if compact(p.title) and (compact(p.title) in t or t in compact(p.title))]
            if hit:
                res["program"] = hit[0]
    return res


def scan_job(db: Session, settings: Settings, job: ImportJob) -> None:
    try:
        videos = find_videos(Path(job.path or ""), settings)
    except (PolicyError, OSError, zipfile.BadZipFile) as e:
        job.status, job.error = "failed", str(e)[:500]
        return
    media_ids = []
    for v in videos:
        try:
            info = probe_file(v)
        except Exception as e:
            log.info("skip %s: %s", v.name, e)
            continue
        if not info.get("video") or (info.get("duration_s") or 0) < MIN_DURATION_S:
            continue
        g = guess_from_name(db, settings, v.name if job.kind == "file" else f"{job.name} {v.name}")
        prog: EpgProgram | None = g.get("program")
        channel_id = job.channel_id or (prog.channel_id if prog else g.get("channel_id"))
        if prog:
            start = prog.start_time
        elif "date" in g:
            hh, mm = g.get("time", (0, 0))
            start = g["date"].replace(hour=hh, minute=mm, tzinfo=ZoneInfo(settings.timezone))
        else:
            start = datetime.fromtimestamp(v.stat().st_mtime, tz=UTC)
        try:
            mf = publish_media(
                db,
                settings,
                v,
                origin="import",
                channel_id=channel_id,
                program=prog,
                title=(prog.subtitle or prog.title) if prog else g["title"],
                start=start,
                move=False,
                show_title=prog.title if prog else g["title"],
            )
            media_ids.append(mf.id)
        except FileExistsError:
            continue
    job.media_ids, job.program_id = media_ids, None
    job.status = "ready" if media_ids else "failed"
    job.error = None if media_ids else "no importable video files found"
    events.emit("import.completed", import_id=job.id, media=len(media_ids), status=job.status)
