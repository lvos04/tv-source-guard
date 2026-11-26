"""REST API /api/v1 (CLAUDE_PLAN §11) + stream endpoints (/live, M3U, XMLTV, signed media)."""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import epg, events, importer, planner, retention
from .. import search as search_mod
from ..channels import all_channels, resolve_text
from ..db import get_db, session_scope, utcnow
from ..discovery import discover, ordered_sources
from ..media import delete_media
from ..models import (
    KV,
    ApiToken,
    AuditEvent,
    Channel,
    ChannelPlan,
    ChannelRequest,
    ChannelSourceBinding,
    EpgProgram,
    ImportJob,
    LiveSourceCandidate,
    LiveSourceProvider,
    MediaFile,
    RecordingJob,
    Source,
)
from ..netpolicy import PolicyError, check_url
from ..orchestrator import Engine
from ..probe import input_args, probe_source
from ..providers import PROVIDER_TYPES, fetch_candidates, validate_provider
from ..security import Principal, authenticate, hash_token, redact, require, sign, verify_signature

router = APIRouter(prefix="/api/v1")
stream_router = APIRouter()
VIEW, REC, ADMIN = Depends(require("viewer")), Depends(require("recorder")), Depends(require("admin"))
VIEW_Q = Depends(require("viewer", allow_query=True))
SOURCE_TYPES = {"hls", "http_ts", "dvb", "satip", "enigma2", "capture", "file", "custom"}
_ID = r"^[a-z0-9][a-z0-9_-]{0,63}$"


def eng(request: Request) -> Engine:
    return request.app.state.engine


def settings_of(request: Request):
    return request.app.state.settings


def get_or_404(db: Session, model, key):
    row = db.get(model, key)
    if row is None:
        raise HTTPException(404, f"{model.__name__} not found")
    return row


def audit(db: Session, p: Principal, action: str, **detail: Any) -> None:
    db.add(AuditEvent(actor=p.name, action=action, detail={k: str(v)[:200] for k, v in detail.items()}))


def ch_out(db: Session, ch: Channel, request: Request | None = None) -> dict[str, Any]:
    cur, nxt = epg.now_next(db, ch.id)
    srcs = ordered_sources(db, ch.id)
    plan = db.scalar(select(ChannelPlan).where(ChannelPlan.channel_id == ch.id))
    return {
        "id": ch.id,
        "name": ch.name,
        "country": ch.country,
        "epg_id": ch.epg_id,
        "category": ch.category,
        "language": ch.language,
        "aliases": ch.aliases,
        "tags": ch.tags,
        "logo_path": ch.logo_path,
        "is_favorite": ch.is_favorite,
        "is_active": ch.is_active,
        "is_custom": ch.is_custom,
        "current_program": cur.title if cur else None,
        "next_program": nxt.title if nxt else None,
        "source_health": srcs[0].health_status if srcs else "none",
        "sources": len(srcs),
        "plan": {"mode": plan.mode, "status": plan.status} if plan else None,
        "live_url": f"/live/{ch.id}/index.m3u8" if srcs else None,
    }


# ==== channels ==============================================================================================
class ChannelIn(BaseModel):
    id: str = Field(pattern=_ID)
    name: str = Field(min_length=1, max_length=200)
    country: str = Field("NL", pattern=r"^[A-Z]{2}$")
    epg_id: str | None = Field(None, max_length=200)
    category: str = Field("general", max_length=40)
    language: str = Field("nl", max_length=8)
    aliases: list[str] = Field(default_factory=list, max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=20)
    is_favorite: bool = False
    is_active: bool = True


@router.get("/channels")
def list_channels(
    db: Session = Depends(get_db),
    _: Principal = VIEW,
    q: str | None = None,
    category: str | None = None,
    favorite: bool | None = None,
):
    rows = list(db.scalars(select(Channel).order_by(Channel.name)))
    if q:
        n = q.lower()
        rows = [c for c in rows if n in c.name.lower() or any(n in a for a in c.aliases or [])]
    if category:
        rows = [c for c in rows if category in (c.tags or []) or c.category == category]
    if favorite is not None:
        rows = [c for c in rows if c.is_favorite == favorite]
    return [ch_out(db, c) for c in rows]


@router.post("/channels", status_code=201)
def create_channel(body: ChannelIn, db: Session = Depends(get_db), p: Principal = ADMIN):
    if db.get(Channel, body.id):
        raise HTTPException(409, "channel exists")
    from ..channels import normalize

    ch = Channel(**{**body.model_dump(), "aliases": [normalize(a) for a in body.aliases]}, is_custom=True)
    db.add(ch)
    audit(db, p, "channel.create", id=body.id)
    db.flush()
    return ch_out(db, ch)


@router.get("/channels/{cid}")
def get_channel(cid: str, db: Session = Depends(get_db), _: Principal = VIEW):
    return ch_out(db, get_or_404(db, Channel, cid))


@router.put("/channels/{cid}")
def update_channel(cid: str, body: dict[str, Any], db: Session = Depends(get_db), p: Principal = REC):
    ch = get_or_404(db, Channel, cid)
    allowed = (
        {"is_favorite", "is_active"}
        if not p.allows("admin")
        else {"name", "epg_id", "category", "aliases", "tags", "is_favorite", "is_active", "description"}
    )
    for k, v in body.items():
        if k not in allowed:
            raise HTTPException(
                403 if k in {"name", "epg_id", "category", "aliases", "tags", "description"} else 400,
                f"field '{k}' not editable",
            )
        setattr(ch, k, v)
    audit(db, p, "channel.update", id=cid, fields=list(body))
    return ch_out(db, ch)


@router.delete("/channels/{cid}", status_code=204)
def delete_channel(cid: str, db: Session = Depends(get_db), p: Principal = ADMIN):
    ch = get_or_404(db, Channel, cid)
    if not ch.is_custom:
        ch.is_active = False  # seed channels are deactivated, not deleted
    else:
        db.delete(ch)
    audit(db, p, "channel.delete", id=cid)


@router.get("/channels/{cid}/epg")
def channel_epg(
    cid: str, db: Session = Depends(get_db), _: Principal = VIEW, day: date | None = None, request: Request = None
):
    get_or_404(db, Channel, cid)
    tz = ZoneInfo(settings_of(request).timezone)
    start = datetime.combine(day or datetime.now(tz).date(), datetime.min.time(), tz)
    rows = db.scalars(
        select(EpgProgram)
        .where(
            EpgProgram.channel_id == cid,
            EpgProgram.end_time > start.astimezone(UTC),
            EpgProgram.start_time < (start + timedelta(days=1)).astimezone(UTC),
        )
        .order_by(EpgProgram.start_time)
    )
    return [prog_out(p) for p in rows]


def prog_out(p: EpgProgram) -> dict[str, Any]:
    return {
        "id": p.id,
        "channel_id": p.channel_id,
        "start": p.start_time.isoformat(),
        "end": p.end_time.isoformat(),
        "title": p.title,
        "subtitle": p.subtitle,
        "description": p.description,
        "categories": p.categories,
        "season": p.season,
        "episode": p.episode,
        "low_confidence": p.low_confidence,
    }


@router.get("/channels/{cid}/sources")
def channel_sources(cid: str, db: Session = Depends(get_db), _: Principal = VIEW):
    get_or_404(db, Channel, cid)
    ranks = {
        b.source_id: b.rank
        for b in db.scalars(select(ChannelSourceBinding).where(ChannelSourceBinding.channel_id == cid))
    }
    rows = db.scalars(select(Source).where(Source.channel_id == cid))
    return sorted([src_out(s, ranks.get(s.id)) for s in rows], key=lambda s: (s["rank"] is None, s["rank"] or 0))


class RecordNow(BaseModel):
    minutes: int | None = Field(None, ge=1, le=24 * 60)  # default: until end of current programme (or 60 min)
    quality_profile: Literal["original", "1080p", "720p", "audio_only"] = "original"


@router.post("/channels/{cid}/record", status_code=201)
def record_now(cid: str, body: RecordNow, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    get_or_404(db, Channel, cid)
    now = utcnow()
    cur, _ = epg.now_next(db, cid)
    end = now + timedelta(minutes=body.minutes) if body.minutes else (cur.end_time if cur else now + timedelta(hours=1))
    job = RecordingJob(
        dedupe_key=f"manual:{uuid.uuid4().hex}",
        channel_id=cid,
        program_id=cur.id if cur else None,
        title=cur.title if cur else f"Opname {cid}",
        start_at=now,
        end_at=end,
        quality_profile=body.quality_profile,
        manual=True,
        status="queued",
    )
    db.add(job)
    audit(db, p, "recording.start", channel=cid)
    db.commit()
    eng(request).recorder.tick()
    return job_out(db.get(RecordingJob, job.id))


@router.get("/channels/{cid}/recordings")
def channel_recordings(cid: str, db: Session = Depends(get_db), _: Principal = VIEW):
    return [
        job_out(j)
        for j in db.scalars(
            select(RecordingJob).where(RecordingJob.channel_id == cid).order_by(RecordingJob.start_at.desc()).limit(200)
        )
    ]


# ==== desired channels ======================================================================================
class DesiredIn(BaseModel):
    names: list[str] | None = Field(None, max_length=200)
    text: str | None = Field(None, max_length=2000)


@router.get("/desired-channels")
def desired(db: Session = Depends(get_db), _: Principal = VIEW):
    return [
        {
            "id": r.id,
            "requested_name": r.requested_name,
            "status": r.status,
            "channel_id": r.resolved_channel_id,
            "options": r.options,
            "active": r.active,
        }
        for r in db.scalars(select(ChannelRequest).order_by(ChannelRequest.id))
    ]


@router.post("/desired-channels")
def add_desired(body: DesiredIn, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    res = eng(request).request_channels(db, names=body.names, text=body.text)
    audit(db, p, "desired.add", n=len(res["resolved"]))
    return res


@router.post("/desired-channels/resolve")
def resolve_preview(body: DesiredIn, db: Session = Depends(get_db), _: Principal = VIEW):
    r = resolve_text(body.text or ", ".join(body.names or []), all_channels(db))
    return {"resolved": r.resolved, "ambiguous": r.ambiguous, "unknown": r.unknown, "intents": r.intents}


class Choose(BaseModel):
    channel_id: str | None = Field(None, pattern=_ID)
    active: bool | None = None


@router.put("/desired-channels/{rid}")
def choose_desired(rid: int, body: Choose, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    row = get_or_404(db, ChannelRequest, rid)
    if body.channel_id:
        eng(request).choose(db, rid, body.channel_id)
    if body.active is not None:
        row.active = body.active
    audit(db, p, "desired.update", id=rid)
    return {"id": row.id, "status": row.status, "channel_id": row.resolved_channel_id, "active": row.active}


@router.delete("/desired-channels/{rid}", status_code=204)
def delete_desired(rid: int, db: Session = Depends(get_db), p: Principal = REC):
    db.delete(get_or_404(db, ChannelRequest, rid))
    audit(db, p, "desired.delete", id=rid)


# ==== providers & discovery ================================================================================
class ProviderIn(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    trust: float = Field(0.8, ge=0, le=1)


def prov_out(p: LiveSourceProvider) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "type": p.type,
        "config": p.config,
        "enabled": p.enabled,
        "trust": p.trust,
        "from_file": p.from_file,
        "health_status": p.health_status,
        "last_error": p.last_error,
        "last_checked_at": p.last_checked_at.isoformat() if p.last_checked_at else None,
    }


@router.get("/live-source-providers")
def list_providers(db: Session = Depends(get_db), _: Principal = VIEW):
    return {"types": sorted(PROVIDER_TYPES), "providers": [prov_out(p) for p in db.scalars(select(LiveSourceProvider))]}


@router.post("/live-source-providers", status_code=201)
def create_provider(body: ProviderIn, request: Request, db: Session = Depends(get_db), p: Principal = ADMIN):
    validate_provider(body.name, body.type, body.config, settings_of(request))
    if db.scalar(select(LiveSourceProvider).where(LiveSourceProvider.name == body.name)):
        raise HTTPException(409, "provider exists")
    row = LiveSourceProvider(**body.model_dump())
    db.add(row)
    audit(db, p, "provider.create", name=body.name, type=body.type)
    db.flush()
    return prov_out(row)


@router.put("/live-source-providers/{pid}")
def update_provider(pid: int, body: ProviderIn, request: Request, db: Session = Depends(get_db), p: Principal = ADMIN):
    row = get_or_404(db, LiveSourceProvider, pid)
    validate_provider(body.name, body.type, body.config, settings_of(request))
    for k, v in body.model_dump().items():
        setattr(row, k, v)
    row.from_file = False
    audit(db, p, "provider.update", id=pid)
    return prov_out(row)


@router.delete("/live-source-providers/{pid}", status_code=204)
def delete_provider(pid: int, db: Session = Depends(get_db), p: Principal = ADMIN):
    db.delete(get_or_404(db, LiveSourceProvider, pid))
    audit(db, p, "provider.delete", id=pid)


@router.post("/live-source-providers/{pid}/test")
def test_provider(pid: int, request: Request, db: Session = Depends(get_db), _: Principal = ADMIN):
    row = get_or_404(db, LiveSourceProvider, pid)
    try:
        rows = fetch_candidates(row, settings_of(request), query="NPO 1")
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}
    return {"ok": True, "candidates": len(rows), "sample": [r.get("title") for r in rows[:10]]}


class DiscoverIn(BaseModel):
    providers: list[str] | None = None
    min_score: float | None = Field(None, ge=0, le=1)
    probe_seconds: float | None = Field(None, ge=1, le=10)
    dry_run: bool = False


@router.post("/channels/{cid}/discover-live")
def discover_live(cid: str, body: DiscoverIn, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    get_or_404(db, Channel, cid)
    db.commit()
    return discover([cid], settings_of(request), body.providers, body.dry_run, body.min_score, body.probe_seconds)


@router.get("/channels/{cid}/live-candidates")
def live_candidates(cid: str, db: Session = Depends(get_db), _: Principal = VIEW):
    last = db.scalar(
        select(LiveSourceCandidate.run_id)
        .where(LiveSourceCandidate.channel_id == cid)
        .order_by(LiveSourceCandidate.id.desc())
    )
    rows = (
        db.scalars(
            select(LiveSourceCandidate)
            .where(LiveSourceCandidate.run_id == last)
            .order_by(LiveSourceCandidate.score.desc())
        )
        if last
        else []
    )
    return [
        {
            "id": c.id,
            "title": c.title,
            "url": redact(c.url, []),
            "protocol": c.protocol,
            "score": c.score,
            "explain": c.score_detail,
            "probe_status": c.probe_status,
            "probe": c.probe,
        }
        for c in rows
    ]


class SelectIn(BaseModel):
    source_id: int


@router.post("/channels/{cid}/select-source")
def select_source(cid: str, body: SelectIn, db: Session = Depends(get_db), p: Principal = REC):
    """Pin a source as primary for this channel (never auto-retired)."""
    src = get_or_404(db, Source, body.source_id)
    if src.channel_id != cid:
        raise HTTPException(400, "source belongs to another channel")
    for s in db.scalars(select(Source).where(Source.channel_id == cid)):
        s.pinned = s.id == src.id
    binds = [
        b
        for b in db.scalars(
            select(ChannelSourceBinding)
            .where(ChannelSourceBinding.channel_id == cid)
            .order_by(ChannelSourceBinding.rank)
        )
        if b.source_id != src.id
    ]
    db.execute(delete(ChannelSourceBinding).where(ChannelSourceBinding.channel_id == cid))
    db.flush()
    db.add(ChannelSourceBinding(channel_id=cid, source_id=src.id, rank=0, score=src.score))
    for i, b in enumerate(binds, 1):
        db.add(ChannelSourceBinding(channel_id=cid, source_id=b.source_id, rank=i, score=b.score))
    if src.health_status == "retired":
        src.health_status, src.retired_reason = "unverified", None
    audit(db, p, "source.pin", channel=cid, source=src.id)
    return {"channel_id": cid, "primary_source_id": src.id}


# ==== sources ==================================================================================================
class SourceIn(BaseModel):
    channel_id: str = Field(pattern=_ID)
    type: str
    name: str = Field("", max_length=200)
    url: str = Field(max_length=4096)
    config: dict[str, Any] = Field(default_factory=dict)
    priority: int = 0
    enabled: bool = True
    legal_risk_flag: Literal["low", "medium", "high", "unknown"] = "unknown"


def src_out(s: Source, rank: int | None = None) -> dict[str, Any]:
    return {
        "id": s.id,
        "channel_id": s.channel_id,
        "type": s.type,
        "name": s.name,
        "url": redact(s.url, []),
        "manual": s.manual,
        "pinned": s.pinned,
        "enabled": s.enabled,
        "rank": rank,
        "health_status": s.health_status,
        "score": s.score,
        "explain": s.score_detail,
        "measured_latency_ms": s.measured_latency_ms,
        "measured_bitrate_kbps": s.measured_bitrate_kbps,
        "resolution": f"{s.width}x{s.height}" if s.width else None,
        "video_codec": s.video_codec,
        "success_count": s.success_count,
        "failure_count": s.failure_count,
        "legal_risk_flag": s.legal_risk_flag,
        "retired_reason": s.retired_reason,
        "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
    }


def _validate_source(body: SourceIn, request: Request) -> None:
    if body.type not in SOURCE_TYPES:
        raise HTTPException(400, f"type must be one of {sorted(SOURCE_TYPES)}")
    input_args(body.type, body.url, settings_of(request), body.config)  # raises PolicyError


@router.get("/sources")
def list_sources(db: Session = Depends(get_db), _: Principal = VIEW, channel_id: str | None = None):
    q = select(Source)
    if channel_id:
        q = q.where(Source.channel_id == channel_id)
    return [src_out(s) for s in db.scalars(q.order_by(Source.channel_id, Source.id))]


@router.post("/sources", status_code=201)
def create_source(body: SourceIn, request: Request, db: Session = Depends(get_db), p: Principal = ADMIN):
    get_or_404(db, Channel, body.channel_id)
    _validate_source(body, request)
    if db.scalar(select(Source).where(Source.channel_id == body.channel_id, Source.url == body.url)):
        raise HTTPException(409, "source exists for this channel")
    src = Source(**body.model_dump(), manual=True)
    db.add(src)
    db.flush()
    nxt = (
        db.scalar(
            select(func.coalesce(func.max(ChannelSourceBinding.rank), -1)).where(
                ChannelSourceBinding.channel_id == body.channel_id
            )
        )
        + 1
    )
    db.add(ChannelSourceBinding(channel_id=body.channel_id, source_id=src.id, rank=nxt, score=0))
    audit(db, p, "source.create", channel=body.channel_id, type=body.type)
    return src_out(src, nxt)


@router.get("/sources/{sid}")
def get_source(sid: int, db: Session = Depends(get_db), _: Principal = VIEW):
    return src_out(get_or_404(db, Source, sid))


@router.put("/sources/{sid}")
def update_source(sid: int, body: SourceIn, request: Request, db: Session = Depends(get_db), p: Principal = ADMIN):
    src = get_or_404(db, Source, sid)
    _validate_source(body, request)
    for k, v in body.model_dump().items():
        setattr(src, k, v)
    audit(db, p, "source.update", id=sid)
    return src_out(src)


@router.delete("/sources/{sid}", status_code=204)
def delete_source(sid: int, db: Session = Depends(get_db), p: Principal = ADMIN):
    db.delete(get_or_404(db, Source, sid))
    audit(db, p, "source.delete", id=sid)


@router.post("/sources/{sid}/test")
@router.post("/sources/{sid}/health-check")
def test_source(sid: int, request: Request, db: Session = Depends(get_db), _: Principal = REC):
    src = get_or_404(db, Source, sid)
    stype, url, cfg = src.type, src.url, dict(src.config or {})
    db.commit()
    res = probe_source(stype, url, settings_of(request), cfg)
    with session_scope() as s2:
        row = s2.get(Source, sid)
        row.last_checked_at = utcnow()
        if res.get("ok"):
            row.health_status = "healthy" if row.health_status != "retired" else row.health_status
            row.measured_latency_ms, row.measured_bitrate_kbps = res.get("latency_ms"), res.get("bitrate_kbps")
            row.width, row.height, row.video_codec = res.get("width"), res.get("height"), res.get("video_codec")
        else:
            row.health_status = "down" if row.health_status != "retired" else row.health_status
    return res


# ==== plans =====================================================================================================
class PlanIn(BaseModel):
    mode: str = "record_manual_only"
    categories: list[str] = Field(default_factory=list, max_length=20)
    windows: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    catchup_minutes: int = Field(60, ge=1, le=7 * 24 * 60)
    quality_profile: str = "original"
    retention_days: int = Field(7, ge=0, le=3650)
    max_daily_gb: float = Field(0, ge=0)
    keep_watched_days: int = Field(0, ge=0, le=3650)
    jellyfin_publish: bool = True
    enabled: bool = True


def plan_out(p: ChannelPlan) -> dict[str, Any]:
    return {
        k: getattr(p, k)
        for k in (
            "channel_id",
            "mode",
            "categories",
            "windows",
            "catchup_minutes",
            "quality_profile",
            "retention_days",
            "max_daily_gb",
            "keep_watched_days",
            "jellyfin_publish",
            "enabled",
            "status",
        )
    }


@router.get("/channels/{cid}/plan")
def get_plan(cid: str, db: Session = Depends(get_db), _: Principal = VIEW):
    plan = db.scalar(select(ChannelPlan).where(ChannelPlan.channel_id == cid))
    if plan is None:
        raise HTTPException(404, "no plan")
    return plan_out(plan)


@router.put("/channels/{cid}/plan")
def put_plan(cid: str, body: PlanIn, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    get_or_404(db, Channel, cid)
    plan = eng(request).upsert_plan(db, cid, body.model_dump())
    res = planner.sync_jobs(db, settings_of(request), channel_ids=[cid])
    audit(db, p, "plan.update", channel=cid, mode=body.mode)
    db.commit()
    eng(request).recorder.tick()
    return {**plan_out(plan), "jobs": res}


@router.post("/channels/{cid}/plan/refresh")
def refresh_plan(cid: str, request: Request, db: Session = Depends(get_db), _: Principal = REC):
    res = planner.sync_jobs(db, settings_of(request), channel_ids=[cid])
    db.commit()
    eng(request).recorder.tick()
    return res


@router.post("/plans/dry-run")
def plans_dry_run(
    request: Request, db: Session = Depends(get_db), _: Principal = VIEW, days: float = Query(7, gt=0, le=31)
):
    plans = list(db.scalars(select(ChannelPlan).where(ChannelPlan.enabled.is_(True))))
    return planner.dry_run(db, settings_of(request), plans, days)


# ==== recordings ================================================================================================
def job_out(j: RecordingJob) -> dict[str, Any]:
    return {
        "id": j.id,
        "channel_id": j.channel_id,
        "title": j.title,
        "start_at": j.start_at.isoformat(),
        "end_at": j.end_at.isoformat(),
        "status": j.status,
        "quality_profile": j.quality_profile,
        "source_id": j.source_id,
        "sources_used": j.sources_used,
        "completeness": j.completeness,
        "gaps": j.gaps,
        "segments": len(j.segments or []),
        "media_id": j.media_id,
        "manual": j.manual,
        "error": j.error,
    }


@router.get("/recordings")
def list_recordings(
    db: Session = Depends(get_db), _: Principal = VIEW, status: str | None = None, limit: int = Query(200, le=1000)
):
    q = select(RecordingJob)
    if status:
        q = q.where(RecordingJob.status == status)
    return [job_out(j) for j in db.scalars(q.order_by(RecordingJob.start_at.desc()).limit(limit))]


class ScheduleIn(BaseModel):
    channel_id: str = Field(pattern=_ID)
    start_at: datetime
    end_at: datetime
    title: str = Field("", max_length=300)
    quality_profile: Literal["original", "1080p", "720p", "audio_only"] = "original"


@router.post("/recordings", status_code=201)
def schedule_recording(body: ScheduleIn, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    get_or_404(db, Channel, body.channel_id)
    if body.start_at.tzinfo is None or body.end_at <= body.start_at:
        raise HTTPException(400, "start_at/end_at must be timezone-aware and end after start")
    job = RecordingJob(
        dedupe_key=f"manual:{body.channel_id}:{body.start_at.astimezone(UTC):%Y%m%dT%H%M%S}",
        channel_id=body.channel_id,
        title=body.title or "Handmatige opname",
        start_at=body.start_at,
        end_at=body.end_at,
        quality_profile=body.quality_profile,
        manual=True,
    )
    if db.scalar(select(RecordingJob.id).where(RecordingJob.dedupe_key == job.dedupe_key)):
        raise HTTPException(409, "a recording for this channel and start time exists")
    db.add(job)
    audit(db, p, "recording.schedule", channel=body.channel_id)
    db.commit()
    eng(request).recorder.tick()
    return job_out(db.get(RecordingJob, job.id))


@router.get("/recordings/{jid}")
def get_recording(jid: int, db: Session = Depends(get_db), _: Principal = VIEW):
    j = get_or_404(db, RecordingJob, jid)
    return {**job_out(j), "segments_detail": j.segments}


@router.post("/recordings/{jid}/{action}")
def control_recording(jid: int, action: Literal["pause", "resume", "stop"], request: Request, p: Principal = REC):
    try:
        res = eng(request).recorder.control(jid, action)
    except KeyError as e:
        raise HTTPException(404, "recording not found") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    events.audit(p.name, f"recording.{action}", job=jid)
    return {"id": jid, "action": res}


@router.delete("/recordings/{jid}", status_code=204)
def cancel_recording(jid: int, request: Request, p: Principal = REC):
    try:
        eng(request).recorder.control(jid, "cancel")
    except KeyError as e:
        raise HTTPException(404, "recording not found") from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    events.audit(p.name, "recording.cancel", job=jid)


# ==== import ====================================================================================================
def imp_out(j: ImportJob) -> dict[str, Any]:
    return {
        "id": j.id,
        "kind": j.kind,
        "name": j.name,
        "status": j.status,
        "progress": j.progress,
        "media_ids": j.media_ids,
        "error": j.error,
        "channel_id": j.channel_id,
    }


async def _read_upload(f: UploadFile, limit: int) -> bytes:
    data = await f.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "file too large")
    return data


@router.post("/import/nzb", status_code=201)
async def import_nzb(
    request: Request, file: UploadFile = File(...), channel_id: str | None = Form(None), p: Principal = REC
):
    data = await _read_upload(file, importer.MAX_UPLOAD)
    if b"<nzb" not in data[:4096]:
        raise HTTPException(400, "not an NZB file")
    return await asyncio.to_thread(
        _import, request, p, "nzb", file.filename or "upload.nzb", data=data, channel_id=channel_id
    )


@router.post("/import/torrent", status_code=201)
async def import_torrent(
    request: Request,
    file: UploadFile | None = File(None),
    magnet: str | None = Form(None),
    channel_id: str | None = Form(None),
    p: Principal = REC,
):
    if magnet:
        return await asyncio.to_thread(_import, request, p, "magnet", "magnet", uri=magnet, channel_id=channel_id)
    if file is None:
        raise HTTPException(400, "file or magnet required")
    data = await _read_upload(file, importer.MAX_UPLOAD)
    return await asyncio.to_thread(
        _import, request, p, "torrent", file.filename or "upload.torrent", data=data, channel_id=channel_id
    )


class FileImportIn(BaseModel):
    path: str = Field(max_length=4096)
    channel_id: str | None = Field(None, pattern=_ID)


@router.post("/import/file", status_code=201)
def import_file(body: FileImportIn, request: Request, p: Principal = REC):
    return _import(request, p, "file", Path(body.path).name, path=body.path, channel_id=body.channel_id)


def _import(request: Request, p: Principal, kind: str, name: str, **kw) -> dict[str, Any]:
    with session_scope() as db:
        job = importer.create_job(db, settings_of(request), kind, name, **kw)
        db.add(AuditEvent(actor=p.name, action=f"import.{kind}", detail={"name": name[:200]}))
        jid = job.id
    if kind == "file":
        importer.poll_jobs(settings_of(request))
    with session_scope() as db:
        return imp_out(db.get(ImportJob, jid))


@router.get("/import/jobs")
def import_jobs(db: Session = Depends(get_db), _: Principal = VIEW):
    return [imp_out(j) for j in db.scalars(select(ImportJob).order_by(ImportJob.id.desc()).limit(200))]


@router.get("/import/jobs/{iid}")
def import_job(iid: int, db: Session = Depends(get_db), _: Principal = VIEW):
    return imp_out(get_or_404(db, ImportJob, iid))


# ==== media & search ============================================================================================
def media_out(m: MediaFile, request: Request) -> dict[str, Any]:
    key = request.app.state.sign_key
    return {
        "id": m.id,
        "title": m.title,
        "show_title": m.show_title,
        "channel_id": m.channel_id,
        "air_date": m.air_date.isoformat() if m.air_date else None,
        "duration_ms": m.duration_ms,
        "size_bytes": m.size_bytes,
        "codec_video": m.codec_video,
        "codec_audio": m.codec_audio,
        "resolution": f"{m.width}x{m.height}" if m.width else None,
        "origin": m.origin,
        "completeness": m.completeness,
        "status": m.status,
        "description": m.description,
        "topics": m.topics,
        "keep": m.keep,
        "watched_at": m.watched_at.isoformat() if m.watched_at else None,
        "stream_url": f"/media/{m.id}/stream?sig={sign(key, f'media:{m.id}')}",
        "thumbnail_url": f"/media/{m.id}/thumbnail?sig={sign(key, f'thumb:{m.id}')}" if m.thumb_path else None,
    }


@router.get("/media")
def list_media(
    request: Request,
    db: Session = Depends(get_db),
    _: Principal = VIEW,
    channel_id: str | None = None,
    limit: int = Query(200, le=1000),
):
    q = select(MediaFile).where(MediaFile.status != "deleted")
    if channel_id:
        q = q.where(MediaFile.channel_id == channel_id)
    return [media_out(m, request) for m in db.scalars(q.order_by(MediaFile.air_date.desc()).limit(limit))]


@router.get("/media/{mid}")
def get_media(mid: int, request: Request, db: Session = Depends(get_db), _: Principal = VIEW):
    return media_out(get_or_404(db, MediaFile, mid), request)


@router.delete("/media/{mid}", status_code=204)
def del_media(mid: int, request: Request, db: Session = Depends(get_db), p: Principal = ADMIN):
    delete_media(db, settings_of(request), get_or_404(db, MediaFile, mid))
    audit(db, p, "media.delete", id=mid)


@router.get("/media/{mid}/transcript")
def media_transcript(mid: int, db: Session = Depends(get_db), _: Principal = VIEW):
    m = get_or_404(db, MediaFile, mid)
    if not m.transcript_path or not Path(m.transcript_path).is_file():
        raise HTTPException(404, "no transcript")
    return PlainTextResponse(Path(m.transcript_path).read_text("utf-8", errors="replace"))


class TranscriptIn(BaseModel):
    text: str = Field(max_length=900_000)


@router.put("/media/{mid}/transcript")
def put_transcript(mid: int, body: TranscriptIn, db: Session = Depends(get_db), p: Principal = REC):
    """Attach a transcript (e.g. from an external STT service) so recordings are searchable by speech."""
    from ..ai import attach_transcript

    attach_transcript(db, get_or_404(db, MediaFile, mid), body.text)
    audit(db, p, "media.transcript", id=mid)
    return {"id": mid, "chars": len(body.text)}


class MediaFlags(BaseModel):
    watched: bool | None = None
    keep: bool | None = None


@router.post("/media/{mid}/state")
def media_state(mid: int, body: MediaFlags, db: Session = Depends(get_db), p: Principal = REC):
    """Watched/keep flags (e.g. from Jelly Leon); watched recordings follow keep_watched_days."""
    m = get_or_404(db, MediaFile, mid)
    if body.watched is not None:
        m.watched_at = utcnow() if body.watched else None
    if body.keep is not None:
        m.keep = body.keep
    audit(db, p, "media.state", id=mid)
    return {"id": mid, "watched": m.watched_at is not None, "keep": m.keep}


@router.get("/search")
def search(
    db: Session = Depends(get_db),
    _: Principal = VIEW,
    q: str = Query("", max_length=200),
    channel_id: str | None = None,
    show: str | None = Query(None, max_length=200),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = Query(50, le=200),
):
    return search_mod.search(db, q, channel_id, show, date_from, date_to, limit)


# ==== EPG ===========================================================================================================
@router.post("/epg/import")
async def epg_import(request: Request, file: UploadFile = File(...), p: Principal = ADMIN):
    s = settings_of(request)
    data = await _read_upload(file, s.max_xmltv_bytes)
    res = await asyncio.to_thread(epg.import_xmltv_bytes, data, s, f"upload:{(file.filename or 'xmltv')[:100]}")
    with session_scope() as db:
        jobs = planner.sync_jobs(db, s)
    events.audit(p.name, "epg.import", **res)
    return {**res, "jobs": jobs}


@router.post("/epg/refresh")
def epg_refresh(request: Request, _: Principal = ADMIN):
    s = settings_of(request)
    res = epg.refresh_all(s, force=True)
    with session_scope() as db:
        jobs = planner.sync_jobs(db, s)
    return {"sources": res, "jobs": jobs}


# ==== auto start / onboarding ===================================================================================
class AutoStartIn(BaseModel):
    channels: list[str] | None = Field(None, max_length=200)
    text: str | None = Field(None, max_length=2000)
    plan_mode: str | None = None
    quality_profile: Literal["original", "1080p", "720p", "audio_only"] = "original"
    retention_days: int = Field(7, ge=0, le=3650)
    publish_to_jellyfin: bool = True
    categories: list[str] | None = None
    windows: list[dict[str, Any]] | None = None
    catchup_minutes: int | None = Field(None, ge=1)
    max_daily_gb: float | None = Field(None, ge=0)
    providers: list[str] | None = None
    min_score: float | None = Field(None, ge=0, le=1)
    probe_seconds: float | None = Field(None, ge=1, le=10)
    dry_run: bool = False
    days: float = Field(1, gt=0, le=31)


@router.post("/auto/start")
def auto_start(body: AutoStartIn, request: Request, p: Principal = REC):
    if not body.channels and not body.text:
        raise HTTPException(400, "channels or text required")
    data = body.model_dump(exclude_none=True)
    if body.plan_mode is None:
        data.pop("plan_mode", None)
    res = eng(request).auto_start(data)
    if not body.dry_run:
        events.audit(p.name, "auto.start", channels=res["resolved_channels"])
    return res


@router.get("/auto/status")
def auto_status(request: Request, db: Session = Depends(get_db), _: Principal = VIEW):
    e = eng(request)
    counts = dict(db.execute(select(RecordingJob.status, func.count()).group_by(RecordingJob.status)).all())
    onboarding = db.get(KV, "onboarding_done")
    return {
        "onboarding_done": bool(onboarding and onboarding.value),
        "started_at": e.started_at.isoformat(),
        "desired_channels": e.desired_channel_ids(db),
        "recordings_active": e.recorder.running(),
        "live_active": e.live.active(),
        "jobs": counts,
        "unresolved": [
            r.requested_name
            for r in db.scalars(
                select(ChannelRequest).where(
                    ChannelRequest.status.in_(("ambiguous", "unknown")), ChannelRequest.active.is_(True)
                )
            )
        ],
        "degraded_plans": list(db.scalars(select(ChannelPlan.channel_id).where(ChannelPlan.status == "degraded"))),
        "recent_events": list(events.recent)[-30:],
    }


@router.post("/auto/refresh")
def auto_refresh(request: Request, _: Principal = REC):
    return eng(request).startup()


@router.post("/retention/run")
def run_retention(request: Request, db: Session = Depends(get_db), p: Principal = ADMIN, dry_run: bool = True):
    res = retention.apply_retention(db, settings_of(request), dry_run=dry_run)
    if not dry_run:
        audit(db, p, "retention.run", deleted=len(res.get("deleted", [])))
    return res


# ==== tokens ======================================================================================================
class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    role: Literal["viewer", "recorder", "admin"]


@router.post("/tokens", status_code=201)
def create_token(body: TokenIn, db: Session = Depends(get_db), p: Principal = ADMIN):
    import secrets

    tok = secrets.token_urlsafe(32)
    db.add(ApiToken(name=body.name, role=body.role, token_hash=hash_token(tok)))
    audit(db, p, "token.create", name=body.name, role=body.role)
    return {"name": body.name, "role": body.role, "token": tok, "note": "shown once"}


@router.get("/tokens")
def list_tokens(db: Session = Depends(get_db), _: Principal = ADMIN):
    return [{"id": t.id, "name": t.name, "role": t.role, "revoked": t.revoked} for t in db.scalars(select(ApiToken))]


@router.delete("/tokens/{tid}", status_code=204)
def revoke_token(tid: int, db: Session = Depends(get_db), p: Principal = ADMIN):
    get_or_404(db, ApiToken, tid).revoked = True
    audit(db, p, "token.revoke", id=tid)


@router.get("/me")
def me(p: Principal = VIEW):
    return {"name": p.name, "role": p.role}


@router.get("/audit")
def audit_log(db: Session = Depends(get_db), _: Principal = ADMIN, limit: int = Query(200, le=1000)):
    return [
        {"at": a.at.isoformat(), "actor": a.actor, "action": a.action, "detail": a.detail}
        for a in db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit))
    ]


# ==== Jellyfin / Jelly Leon ====================================================================================
def _base(request: Request) -> str:
    return (settings_of(request).public_base_url or str(request.base_url)).rstrip("/")


def _qtoken(request: Request) -> str:
    """Token to embed in M3U links: the caller's own token (viewer or higher)."""
    auth = request.headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else request.query_params.get("token", "")


@router.get("/jellyfin/channels")
def jf_channels(request: Request, db: Session = Depends(get_db), _: Principal = VIEW_Q):
    out = []
    for ch in all_channels(db):
        plan = db.scalar(select(ChannelPlan).where(ChannelPlan.channel_id == ch.id))
        srcs = ordered_sources(db, ch.id)
        if not plan and not srcs:
            continue
        cur, nxt = epg.now_next(db, ch.id)
        out.append(
            {
                "id": ch.id,
                "name": ch.name,
                "logo": ch.logo_path,
                "group": ch.category,
                "live": bool(srcs),
                "current_program": cur.title if cur else None,
                "next_program": nxt.title if nxt else None,
                "live_url": f"/live/{ch.id}/index.m3u8" if srcs else None,
                "source_health": srcs[0].health_status if srcs else "none",
                "plan": {
                    "mode": plan.mode,
                    "retention_days": plan.retention_days,
                    "quality": plan.quality_profile,
                    "jellyfin_publish": plan.jellyfin_publish,
                    "status": plan.status,
                }
                if plan
                else None,
            }
        )
    return {"channels": out, "library_path": str(settings_of(request).recordings_dir)}


@router.get("/jellyfin/epg")
def jf_epg(
    request: Request,
    db: Session = Depends(get_db),
    _: Principal = VIEW_Q,
    channel: str | None = None,
    day: date | None = None,
):
    tz = ZoneInfo(settings_of(request).timezone)
    start = datetime.combine(day or datetime.now(tz).date(), datetime.min.time(), tz)
    q = select(EpgProgram).where(
        EpgProgram.end_time > start.astimezone(UTC), EpgProgram.start_time < (start + timedelta(days=1)).astimezone(UTC)
    )
    if channel:
        q = q.where(EpgProgram.channel_id == channel)
    return {"programs": [prog_out(p) for p in db.scalars(q.order_by(EpgProgram.channel_id, EpgProgram.start_time))]}


def _m3u_channels(db: Session) -> list[Channel]:
    return [ch for ch in all_channels(db) if ordered_sources(db, ch.id)]


@router.get("/jellyfin/live.m3u")
def jf_m3u(request: Request, db: Session = Depends(get_db), _: Principal = VIEW_Q):
    """M3U tuner playlist for Jellyfin Live TV (Add tuner -> M3U). Links carry the caller's token."""
    base, tok = _base(request), _qtoken(request)
    lines = ["#EXTM3U"]
    for ch in _m3u_channels(db):
        name = re.sub(r'[",\r\n]', " ", ch.name)
        lines.append(f'#EXTINF:-1 tvg-id="{ch.id}" tvg-name="{name}" group-title="{ch.category}",{name}')
        lines.append(f"{base}/live/{ch.id}/index.m3u8?token={tok}")
    return PlainTextResponse("\n".join(lines) + "\n", media_type="audio/x-mpegurl")


@router.get("/jellyfin/xmltv.xml")
def jf_xmltv(db: Session = Depends(get_db), _: Principal = VIEW_Q, days: int = Query(3, ge=1, le=14)):
    root = ET.Element("tv", {"generator-info-name": "Leon TV Source Architect"})
    chans = all_channels(db)
    for ch in chans:
        c = ET.SubElement(root, "channel", {"id": ch.id})
        ET.SubElement(c, "display-name").text = ch.name
    now = utcnow()
    for p in db.scalars(
        select(EpgProgram)
        .where(EpgProgram.end_time > now - timedelta(hours=6), EpgProgram.start_time < now + timedelta(days=days))
        .order_by(EpgProgram.channel_id, EpgProgram.start_time)
    ):
        e = ET.SubElement(
            root,
            "programme",
            {
                "channel": p.channel_id,
                "start": p.start_time.strftime("%Y%m%d%H%M%S +0000"),
                "stop": p.end_time.strftime("%Y%m%d%H%M%S +0000"),
            },
        )
        ET.SubElement(e, "title", {"lang": "nl"}).text = p.title
        if p.subtitle:
            ET.SubElement(e, "sub-title", {"lang": "nl"}).text = p.subtitle
        if p.description:
            ET.SubElement(e, "desc", {"lang": "nl"}).text = p.description
        for cat in p.categories or []:
            ET.SubElement(e, "category", {"lang": "nl"}).text = cat
        if p.season or p.episode:
            ET.SubElement(
                e, "episode-num", {"system": "xmltv_ns"}
            ).text = f"{(p.season or 1) - 1}.{(p.episode or 1) - 1}."
    return Response(ET.tostring(root, encoding="utf-8", xml_declaration=True), media_type="application/xml")


@router.get("/jellyfin/live-playlists")
def jf_playlists(request: Request, db: Session = Depends(get_db), _: Principal = VIEW_Q):
    tok = _qtoken(request)
    return {
        "m3u": f"{_base(request)}/api/v1/jellyfin/live.m3u?token={tok}",
        "xmltv": f"{_base(request)}/api/v1/jellyfin/xmltv.xml?token={tok}",
        "channels": [{"id": c.id, "url": f"{_base(request)}/live/{c.id}/index.m3u8"} for c in _m3u_channels(db)],
    }


@router.get("/jellyfin/status")
def jf_status(request: Request, db: Session = Depends(get_db), _: Principal = VIEW):
    s = settings_of(request)
    return {
        "library_path": str(s.recordings_dir),
        "media_ready": db.scalar(select(func.count()).select_from(MediaFile).where(MediaFile.status == "ready")),
        "scan_configured": bool(s.jellyfin.get("url") and s.jellyfin.get("api_key")),
    }


@router.post("/jellyfin/sync")
@router.post("/jellyfin/publish")
def jf_publish(request: Request, _: Principal = REC):
    return eng(request).publish_jellyfin()


# ==== home-control-hub / my_house =============================================================================
class HomeCmd(BaseModel):
    channel: str = Field(max_length=200)
    minutes: int | None = Field(None, ge=1, le=24 * 60)
    room: str | None = Field(None, max_length=100)


@router.post("/home/commands/start-recording", status_code=201)
def home_start(body: HomeCmd, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    from ..channels import resolve_one

    st, opts = resolve_one(body.channel, all_channels(db))
    if st != "resolved":
        raise HTTPException(400, {"status": st, "options": opts})
    return record_now(opts[0]["id"], RecordNow(minutes=body.minutes), request, db, p)


@router.post("/home/commands/stop-recording")
def home_stop(body: HomeCmd, request: Request, db: Session = Depends(get_db), p: Principal = REC):
    from ..channels import resolve_one

    st, opts = resolve_one(body.channel, all_channels(db))
    if st != "resolved":
        raise HTTPException(400, {"status": st, "options": opts})
    running = list(
        db.scalars(
            select(RecordingJob).where(
                RecordingJob.channel_id == opts[0]["id"], RecordingJob.status.in_(("recording", "paused"))
            )
        )
    )
    db.commit()
    for j in running:
        eng(request).recorder.control(j.id, "stop")
    return {"stopped": [j.id for j in running]}


@router.get("/home/state")
def home_state(request: Request, db: Session = Depends(get_db), _: Principal = VIEW):
    rec = {j.channel_id for j in db.scalars(select(RecordingJob).where(RecordingJob.status == "recording"))}
    out = []
    for cid in sorted(rec | set(eng(request).live.active())):
        ch = db.get(Channel, cid)
        cur, _n = epg.now_next(db, cid)
        out.append(
            {
                "device": "leon-tv",
                "active": True,
                "channel": ch.name if ch else cid,
                "channel_id": cid,
                "program": cur.title if cur else None,
                "recording": cid in rec,
                "live": cid in eng(request).live.active(),
            }
        )
    return {"channels": out}


# ==== platform connector (contract §6, read-only subset) =============================================================
@router.get("/connector/health", include_in_schema=False)
@stream_router.get("/connector/v1/health")
def connector_health(request: Request, db: Session = Depends(get_db), _: Principal = VIEW):
    degraded = db.scalar(select(func.count()).select_from(ChannelPlan).where(ChannelPlan.status == "degraded"))
    failed = db.scalar(
        select(func.count())
        .select_from(RecordingJob)
        .where(RecordingJob.status == "failed", RecordingJob.updated_at > utcnow() - timedelta(hours=24))
    )
    return {
        "status": "degraded" if degraded or failed else "healthy",
        "details": {"degraded_plans": degraded, "failed_recordings_24h": failed},
    }


@stream_router.get("/connector/v1/discover")
def connector_discover(_: Principal = VIEW):
    return {
        "app_id": "leon-tv-source-architect",
        "capabilities": ["channels", "recordings", "live_hls", "epg", "jellyfin_m3u_xmltv", "search"],
        "api": "/api/openapi.json",
    }


# ==== streams (token in query allowed: players cannot send headers) =============================================
@stream_router.get("/live/{cid}/index.m3u8")
async def live_playlist(cid: str, request: Request, _: Principal = VIEW_Q):
    if not re.match(_ID, cid):
        raise HTTPException(404, "unknown channel")
    try:
        pl = await asyncio.to_thread(eng(request).live.ensure, cid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    from ..live import rewrite_playlist

    tok = request.query_params.get("token")
    return Response(
        rewrite_playlist(pl.read_text(errors="replace"), tok),
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "no-cache"},
    )


@stream_router.get("/live/{cid}/{name}")
def live_segment(cid: str, name: str, request: Request, _: Principal = VIEW_Q):
    try:
        return FileResponse(eng(request).live.segment(cid, name), media_type="video/mp2t")
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@stream_router.get("/media/{mid}/stream")
def media_stream(mid: int, request: Request, sig: str = Query(..., max_length=200)):
    if not verify_signature(request.app.state.sign_key, f"media:{mid}", sig):
        raise HTTPException(403, "invalid or expired signature")
    with session_scope() as db:
        m = get_or_404(db, MediaFile, mid)
        path = Path(m.path)
    if m.status == "deleted" or not path.is_file():
        raise HTTPException(404, "media gone")
    return FileResponse(path)


@stream_router.get("/media/{mid}/thumbnail")
def media_thumb(mid: int, request: Request, sig: str = Query(..., max_length=200)):
    if not verify_signature(request.app.state.sign_key, f"thumb:{mid}", sig):
        raise HTTPException(403, "invalid or expired signature")
    with session_scope() as db:
        m = get_or_404(db, MediaFile, mid)
        thumb = m.thumb_path
    if not thumb or not Path(thumb).is_file():
        raise HTTPException(404, "no thumbnail")
    return FileResponse(thumb, media_type="image/jpeg")


@stream_router.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    with session_scope() as db:
        p = authenticate(ws, db, allow_query=True)  # type: ignore[arg-type]
    if p is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    q = events.subscribe()
    try:
        while True:
            ev = await q.get()
            await ws.send_json(ev)
    except Exception:  # noqa: S110 - client went away
        pass
    finally:
        events.unsubscribe(q)


def _unused() -> None:  # keep imports referenced for linters of optional code paths
    _ = (check_url, PolicyError)
