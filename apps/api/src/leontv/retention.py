"""Retention per channel plan (+watched extension, record_current catch-up) and global storage budget."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import events
from .config import Settings
from .db import utcnow
from .media import delete_media
from .models import ChannelPlan, MediaFile


def expired(mf: MediaFile, plan: ChannelPlan | None, now: datetime) -> str | None:
    if mf.keep or mf.origin != "recording" or plan is None:
        return None  # imports, kept items and channels without plan are never removed by age
    ref = mf.air_date or mf.created_at
    if plan.mode == "record_current":
        end = ref + timedelta(milliseconds=mf.duration_ms or 0)
        if now - end > timedelta(minutes=plan.catchup_minutes):
            return f"catch-up window {plan.catchup_minutes} min passed"
        return None
    days = plan.retention_days
    if mf.watched_at and plan.keep_watched_days:
        days = max(days, plan.keep_watched_days)
    if days and now - ref > timedelta(days=days):
        return f"older than {days} days"
    return None


def apply_retention(
    db: Session, settings: Settings, dry_run: bool = False, now: datetime | None = None
) -> dict[str, Any]:
    now = now or utcnow()
    plans = {p.channel_id: p for p in db.scalars(select(ChannelPlan))}
    media = list(db.scalars(select(MediaFile).where(MediaFile.status == "ready").order_by(MediaFile.air_date)))
    victims: list[tuple[MediaFile, str]] = []
    for mf in media:
        why = expired(mf, plans.get(mf.channel_id or ""), now)
        if why:
            victims.append((mf, why))
    if settings.storage_budget_gb:
        chosen = {m.id for m, _ in victims}
        used = sum(m.size_bytes for m in media if m.id not in chosen)
        budget = settings.storage_budget_gb * 1e9
        for mf in media:  # oldest recordings first
            if used <= budget:
                break
            if mf.id in chosen or mf.keep or mf.origin != "recording":
                continue
            victims.append((mf, "storage budget"))
            used -= mf.size_bytes
    report = [{"media_id": m.id, "title": m.title, "path": m.path, "reason": why} for m, why in victims]
    if not dry_run:
        for mf, why in victims:
            delete_media(db, settings, mf)
            events.emit("retention.deleted", media_id=mf.id, reason=why)
    return {"dry_run": dry_run, "deleted" if not dry_run else "would_delete": report}
