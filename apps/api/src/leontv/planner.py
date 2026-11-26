"""Per-channel plans -> idempotent recording jobs (EPG based, with block fallback), plus dry-run estimates."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import events
from .config import Settings
from .db import utcnow
from .discovery import ordered_sources
from .models import ChannelPlan, EpgProgram, RecordingJob

MODES = {"record_all", "record_current", "record_epg_categories", "record_time_windows", "record_manual_only", "never"}
QUALITY = {"original", "1080p", "720p", "audio_only"}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
CATEGORY_SYNONYMS = {
    "news": {"news", "nieuws", "actualiteiten", "journaal", "current affairs"},
    "documentary": {"documentary", "documentaire", "docu"},
    "sports": {"sports", "sport"},
    "kids": {"kids", "jeugd", "kinderen", "children"},
    "movie": {"movie", "film", "films"},
    "series": {"series", "serie"},
    "entertainment": {"entertainment", "amusement", "show"},
}
BLOCK = timedelta(hours=1)
QUALITY_KBPS = {"1080p": 8192, "720p": 4192, "audio_only": 192}


def validate_plan(data: dict[str, Any]) -> None:
    if data.get("mode", "record_manual_only") not in MODES:
        raise ValueError(f"mode must be one of {sorted(MODES)}")
    if data.get("quality_profile", "original") not in QUALITY:
        raise ValueError(f"quality_profile must be one of {sorted(QUALITY)}")
    for w in data.get("windows") or []:
        if not set(w.get("days", [])) <= set(DAYS):
            raise ValueError("window days must be mon..sun")
        for k in ("start", "end"):
            time.fromisoformat(w[k])
    if int(data.get("retention_days", 7)) < 0:
        raise ValueError("retention_days >= 0")


def _matches_categories(prog: EpgProgram, wanted: list[str]) -> bool:
    cats = {c.lower() for c in prog.categories or []}
    for w in wanted:
        syn = CATEGORY_SYNONYMS.get(w.lower(), {w.lower()})
        if any(any(s in c for s in syn) for c in cats):
            return True
    return False


def _window_ranges(plan: ChannelPlan, tz: ZoneInfo, lo: datetime, hi: datetime) -> list[tuple[datetime, datetime]]:
    """Windows as aware UTC ranges for each local day in [lo, hi]. DST: local wall clock, fold=0."""
    out = []
    d = lo.astimezone(tz).date() - timedelta(days=1)
    while d <= hi.astimezone(tz).date():
        for w in plan.windows or []:
            if DAYS[d.weekday()] not in w.get("days", DAYS):
                continue
            s = datetime.combine(d, time.fromisoformat(w["start"]), tz)
            e_day = d + timedelta(days=1) if time.fromisoformat(w["end"]) <= time.fromisoformat(w["start"]) else d
            e = datetime.combine(e_day, time.fromisoformat(w["end"]), tz)
            out.append((s.astimezone(ZoneInfo("UTC")), e.astimezone(ZoneInfo("UTC"))))
        d += timedelta(days=1)
    return [(s, e) for s, e in out if e > lo and s < hi]


def wanted_jobs(
    db: Session, plan: ChannelPlan, settings: Settings, now: datetime, horizon: timedelta
) -> list[dict[str, Any]]:
    """Desired jobs for one plan in [now, now+horizon]. Pure: does not write."""
    if not plan.enabled or plan.mode in {"never", "record_manual_only"}:
        return []
    tz = ZoneInfo(settings.timezone)
    hi = now + horizon
    if plan.mode == "record_current":
        hi = now + timedelta(seconds=max(settings.scheduler_interval_s * 4, 120))
    progs = list(
        db.scalars(
            select(EpgProgram)
            .where(EpgProgram.channel_id == plan.channel_id, EpgProgram.end_time > now, EpgProgram.start_time < hi)
            .order_by(EpgProgram.start_time)
        )
    )
    pad_pre = timedelta(seconds=0 if plan.mode == "record_all" else settings.recording_pre_padding_s)
    pad_post = timedelta(seconds=0 if plan.mode == "record_all" else settings.recording_post_padding_s)
    jobs = []

    def add(start: datetime, end: datetime, prog: EpgProgram | None, title: str) -> None:
        jobs.append(
            {
                "dedupe_key": f"{plan.channel_id}:{start.astimezone(ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%SZ')}",
                "channel_id": plan.channel_id,
                "program_id": prog.id if prog else None,
                "plan_id": plan.id,
                "title": title,
                "start_at": start - (pad_pre if prog else timedelta()),
                "end_at": end + (pad_post if prog else timedelta()),
                "quality_profile": plan.quality_profile,
            }
        )

    if plan.mode == "record_time_windows":
        for s, e in _window_ranges(plan, tz, now, hi):
            hits = [p for p in progs if p.start_time < e and p.end_time > s]
            if hits:
                for p in hits:
                    add(p.start_time, p.end_time, p, p.title)
            else:
                add(s, e, None, f"Venster {s.astimezone(tz):%H:%M}-{e.astimezone(tz):%H:%M}")
        return _dedupe(jobs)
    for p in progs:
        if plan.mode == "record_epg_categories" and not _matches_categories(p, plan.categories):
            continue
        add(p.start_time, p.end_time, p, p.title)
    if plan.mode in {"record_all", "record_current"} and not progs:
        # no EPG: aligned hour blocks keep record_all/record_current working; block keys are stable too
        start = now.replace(minute=0, second=0, microsecond=0)
        while start < hi:
            add(start, start + BLOCK, None, f"Opname {start.astimezone(tz):%Y-%m-%d %H:%M}")
            start += BLOCK
    return _dedupe(jobs)


def _dedupe(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return list({j["dedupe_key"]: j for j in jobs}.values())


def estimate_bytes(db: Session, job: dict[str, Any], settings: Settings) -> float:
    kbps = QUALITY_KBPS.get(job["quality_profile"])
    if kbps is None:
        src = next(iter(ordered_sources(db, job["channel_id"])), None)
        kbps = src.measured_bitrate_kbps if src and src.measured_bitrate_kbps else settings.default_bitrate_kbps
    return kbps * 1000 / 8 * (job["end_at"] - job["start_at"]).total_seconds()


def sync_jobs(
    db: Session,
    settings: Settings,
    now: datetime | None = None,
    horizon: timedelta = timedelta(hours=36),
    channel_ids: list[str] | None = None,
) -> dict[str, int]:
    """Make queued jobs match the plans. Idempotent: unique dedupe_key, safe on EPG updates, retries, restarts."""
    now = now or utcnow()
    q = select(ChannelPlan)
    if channel_ids:
        q = q.where(ChannelPlan.channel_id.in_(channel_ids))
    created = updated = cancelled = budget = 0
    tz = ZoneInfo(settings.timezone)
    for plan in db.scalars(q):
        want = {j["dedupe_key"]: j for j in wanted_jobs(db, plan, settings, now, horizon)}
        existing = {
            j.dedupe_key: j
            for j in db.scalars(
                select(RecordingJob).where(
                    RecordingJob.channel_id == plan.channel_id,
                    RecordingJob.manual.is_(False),
                    RecordingJob.end_at > now,
                )
            )
        }
        daily: dict[date, float] = {}
        for j in db.scalars(
            select(RecordingJob).where(
                RecordingJob.channel_id == plan.channel_id,
                RecordingJob.status.in_(("recording", "ready", "finalizing")),
                RecordingJob.start_at > now - timedelta(days=2),
            )
        ):
            d = j.start_at.astimezone(tz).date()
            daily[d] = daily.get(d, 0) + estimate_bytes(
                db,
                {
                    "channel_id": j.channel_id,
                    "quality_profile": j.quality_profile,
                    "start_at": j.start_at,
                    "end_at": j.end_at,
                },
                settings,
            )
        for key, j in sorted(want.items(), key=lambda kv: kv[1]["start_at"]):
            row = existing.get(key)
            if row is None:
                if plan.max_daily_gb:
                    d = j["start_at"].astimezone(tz).date()
                    need = estimate_bytes(db, j, settings)
                    if daily.get(d, 0) + need > plan.max_daily_gb * 1e9:
                        budget += 1
                        continue
                    daily[d] = daily.get(d, 0) + need
                if db.scalar(select(RecordingJob.id).where(RecordingJob.dedupe_key == key)):
                    continue  # exists (e.g. manual or older): never duplicate
                db.add(RecordingJob(status="queued", **j))
                created += 1
            elif row.status == "queued" and (
                row.end_at != j["end_at"] or row.title != j["title"] or row.program_id != j["program_id"]
            ):
                row.end_at, row.title, row.program_id = j["end_at"], j["title"], j["program_id"]
                row.start_at, row.quality_profile = j["start_at"], j["quality_profile"]
                updated += 1
        for key, row in existing.items():
            if key not in want and row.status == "queued":
                row.status, row.error = "cancelled", "no longer matches plan/EPG"
                cancelled += 1
    db.flush()
    if created or cancelled or updated:
        events.emit("channel_plan.updated", created=created, updated=updated, cancelled=cancelled)
    return {"created": created, "updated": updated, "cancelled": cancelled, "skipped_budget": budget}


def dry_run(
    db: Session, settings: Settings, plans: list[ChannelPlan], days: float = 1.0, now: datetime | None = None
) -> dict[str, Any]:
    """What would be recorded. Writes nothing (plans may be unsaved, transient objects)."""
    now = now or utcnow()
    horizon = timedelta(days=days)
    out = {"channels": [], "totals": {"recordings": 0, "storage_gb": 0.0}}
    for plan in plans:
        jobs = wanted_jobs(db, plan, settings, now, horizon)
        size = sum(estimate_bytes(db, j, settings) for j in jobs)
        srcs = ordered_sources(db, plan.channel_id)
        out["channels"].append(
            {
                "channel_id": plan.channel_id,
                "mode": plan.mode,
                "recordings": len(jobs),
                "estimated_storage_gb": round(size / 1e9, 2),
                "estimated_storage_per_day_gb": round(size / 1e9 / max(days, 1e-9), 2),
                "source": (
                    {
                        "source_id": srcs[0].id,
                        "url": srcs[0].url,
                        "score": srcs[0].score,
                        "legal_risk_flag": srcs[0].legal_risk_flag,
                    }
                    if srcs
                    else None
                ),
                "fallbacks": len(srcs[1:]),
                "first_jobs": [
                    {"title": j["title"], "start_at": j["start_at"].isoformat(), "end_at": j["end_at"].isoformat()}
                    for j in jobs[:10]
                ],
            }
        )
        out["totals"]["recordings"] += len(jobs)
        out["totals"]["storage_gb"] = round(out["totals"]["storage_gb"] + size / 1e9, 2)
    out["totals"]["high_risk_sources"] = sum(
        1 for c in out["channels"] if c["source"] and c["source"]["legal_risk_flag"] == "high"
    )
    return out
