"""XMLTV import into EpgProgram rows, show registry, low-confidence flags."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import events
from .channels import normalize
from .config import Settings
from .db import session_scope, utcnow
from .models import KV, Channel, EpgProgram, Show
from .netpolicy import read_local_or_fetch
from .xmltv import XmltvChannel, XmltvProgramme, parse_xmltv

log = logging.getLogger("leontv.epg")


def map_xmltv_channels(xch: list[XmltvChannel], channels: list[Channel]) -> dict[str, str]:
    """xmltv channel id -> our channel id (by epg_id, id, then display-name/alias)."""
    by_key: dict[str, str] = {}
    for ch in channels:
        for k in {ch.id, (ch.epg_id or "").lower(), normalize(ch.name), *(ch.aliases or [])}:
            if k:
                by_key.setdefault(k, ch.id)
    out: dict[str, str] = {}
    for x in xch:
        cand = [x.id.lower(), x.id.lower().split(".")[0], *(normalize(n) for n in x.names)]
        hit = next((by_key[c] for c in cand if c in by_key), None)
        if hit:
            out[x.id] = hit
    return out


def get_show(db: Session, title: str, cache: dict[str, Show]) -> Show:
    key = normalize(title)[:300] or "onbekend"
    if key in cache:
        return cache[key]
    show = db.scalar(select(Show).where(Show.norm_title == key))
    if show is None:
        show = Show(title=title[:300], norm_title=key)
        db.add(show)
        db.flush()
    cache[key] = show
    return show


def import_programmes(db: Session, mapping: dict[str, str], progs: list[XmltvProgramme], source: str) -> dict[str, Any]:
    """Upsert by (channel, start). Future programmes of a covered channel that vanished from the feed are removed
    so that the planner cancels their jobs."""
    shows: dict[str, Show] = {}
    per_channel: dict[str, list[XmltvProgramme]] = {}
    for p in progs:
        cid = mapping.get(p.channel)
        if cid:
            per_channel.setdefault(cid, []).append(p)
    added = updated = removed = 0
    now = utcnow()
    for cid, plist in per_channel.items():
        lo, hi = min(p.start for p in plist), max(p.stop for p in plist)
        existing = {
            e.start_time: e
            for e in db.scalars(
                select(EpgProgram).where(
                    EpgProgram.channel_id == cid, EpgProgram.start_time >= lo, EpgProgram.start_time < hi
                )
            )
        }
        keep: set[datetime] = set()
        prev_stop: datetime | None = None
        for p in sorted(plist, key=lambda x: x.start):
            if p.start in keep:
                continue  # duplicate start in feed
            keep.add(p.start)
            dur = (p.stop - p.start).total_seconds()
            low = dur > 6 * 3600 or dur < 60 or not p.desc or (prev_stop is not None and p.start < prev_stop)
            prev_stop = p.stop
            show = get_show(db, p.title, shows)
            row = existing.get(p.start)
            if row is None:
                row = EpgProgram(channel_id=cid, start_time=p.start)
                db.add(row)
                added += 1
            else:
                updated += 1
            row.end_time, row.title, row.subtitle, row.description = p.stop, p.title[:300], p.subtitle, p.desc
            row.categories, row.season, row.episode, row.icon = p.categories, p.season, p.episode, p.icon
            row.show_id, row.epg_source, row.low_confidence = show.id, source[:300], low
        gone = [st for st in existing if st not in keep and st > now]
        if gone:
            removed += (
                db.execute(
                    delete(EpgProgram).where(EpgProgram.channel_id == cid, EpgProgram.start_time.in_(gone))
                ).rowcount
                or 0
            )
    db.flush()
    return {
        "channels": len(per_channel),
        "programmes": added + updated,
        "added": added,
        "updated": updated,
        "removed": removed,
        "unmapped_channels": len({p.channel for p in progs} - set(mapping)),
    }


def import_xmltv_bytes(data: bytes, settings: Settings, source: str) -> dict[str, Any]:
    xch, progs = parse_xmltv(data, settings.max_xmltv_bytes, settings.timezone)
    with session_scope() as db:
        channels = list(db.scalars(select(Channel)))
        mapping = map_xmltv_channels(xch, channels)
        res = import_programmes(db, mapping, progs, source)
        # drop old EPG (keeps the DB small); recordings keep their own metadata copy
        db.execute(delete(EpgProgram).where(EpgProgram.end_time < utcnow() - timedelta(days=14)))
    events.emit("epg.updated", source=source, **res)
    return res


def refresh_all(settings: Settings, force: bool = False) -> list[dict[str, Any]]:
    """Import every configured EPG source (paths on the config volume or user URLs)."""
    with session_scope() as db:
        kv = db.get(KV, "epg_last_refresh")
        last = datetime.fromisoformat(kv.value) if kv else None
    if not force and last and utcnow() - last < timedelta(hours=settings.epg_refresh_hours):
        return []
    sources = list(settings.epg_sources)
    epg_dir = settings.config_dir / "epg"
    if epg_dir.exists():
        sources += [str(p) for p in sorted(epg_dir.glob("*.xml"))]
    results = []
    for ref in dict.fromkeys(sources):
        try:
            results.append(
                {
                    "source": ref,
                    **import_xmltv_bytes(read_local_or_fetch(ref, settings, settings.max_xmltv_bytes), settings, ref),
                }
            )
        except Exception as e:
            log.warning("EPG import failed for %s: %s", ref, e)
            results.append({"source": ref, "error": str(e)[:300]})
    with session_scope() as db:
        db.merge(KV(key="epg_last_refresh", value=utcnow().isoformat()))
    return results


def now_next(db: Session, channel_id: str, at: datetime | None = None) -> tuple[EpgProgram | None, EpgProgram | None]:
    at = at or utcnow()
    cur = db.scalar(
        select(EpgProgram)
        .where(EpgProgram.channel_id == channel_id, EpgProgram.start_time <= at, EpgProgram.end_time > at)
        .order_by(EpgProgram.start_time.desc())
    )
    nxt = db.scalar(
        select(EpgProgram)
        .where(EpgProgram.channel_id == channel_id, EpgProgram.start_time > at)
        .order_by(EpgProgram.start_time)
    )
    return cur, nxt
