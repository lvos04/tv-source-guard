"""ORM models (CLAUDE_PLAN §9). Times are aware UTC."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime, utcnow


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Channel(TimestampMixin, Base):
    __tablename__ = "channels"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2), default="NL")
    epg_id: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40), default="general")
    language: Mapped[str] = mapped_column(String(8), default="nl")
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)  # e.g. ["news"], used by "alle nieuwszenders"
    logo_path: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    is_favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False)


class ChannelRequest(TimestampMixin, Base):
    __tablename__ = "channel_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    requested_name: Mapped[str] = mapped_column(String(200))
    resolved_channel_id: Mapped[str | None] = mapped_column(ForeignKey("channels.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|resolved|ambiguous|unknown
    options: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # candidates when ambiguous
    priority: Mapped[int] = mapped_column(Integer, default=1)
    auto_resolve: Mapped[bool] = mapped_column(Boolean, default=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class LiveSourceProvider(TimestampMixin, Base):
    __tablename__ = "live_source_providers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    type: Mapped[str] = mapped_column(String(40))
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # secrets only as ${NAME} refs
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    trust: Mapped[float] = mapped_column(Float, default=0.8)  # user-set provider reliability 0..1
    from_file: Mapped[bool] = mapped_column(Boolean, default=False)  # managed by live-source-providers.yaml
    health_status: Mapped[str] = mapped_column(String(20), default="unknown")
    last_error: Mapped[str | None] = mapped_column(Text)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Source(TimestampMixin, Base):
    __tablename__ = "sources"
    __table_args__ = (UniqueConstraint("channel_id", "url", name="uq_source_channel_url"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("live_source_providers.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(20))  # hls|http_ts|dvb|satip|enigma2|capture|file|custom
    name: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    legal_risk_flag: Mapped[str] = mapped_column(String(10), default="unknown")  # user-set: low|medium|high|unknown
    health_status: Mapped[str] = mapped_column(
        String(20), default="unverified"
    )  # unverified|healthy|degraded|down|retired
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_failure_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    measured_latency_ms: Mapped[float | None] = mapped_column(Float)
    measured_bitrate_kbps: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    video_codec: Mapped[str | None] = mapped_column(String(40))
    audio_codec: Mapped[str | None] = mapped_column(String(40))
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    failure_count: Mapped[int] = mapped_column(Integer, default=0)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    score_detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    retired_reason: Mapped[str | None] = mapped_column(Text)


class LiveSourceCandidate(Base):
    __tablename__ = "live_source_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("live_source_providers.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    url: Mapped[str] = mapped_column(Text)
    protocol: Mapped[str] = mapped_column(String(20))
    raw: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    probe: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    probe_status: Mapped[str] = mapped_column(String(20), default="pending")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    score_detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ChannelSourceBinding(TimestampMixin, Base):
    __tablename__ = "channel_source_bindings"
    __table_args__ = (UniqueConstraint("channel_id", "source_id", name="uq_binding"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    rank: Mapped[int] = mapped_column(Integer, default=0)  # 0 = primary, 1.. = fallbacks
    score: Mapped[float] = mapped_column(Float, default=0.0)
    last_resolved_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Show(TimestampMixin, Base):
    __tablename__ = "shows"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    norm_title: Mapped[str] = mapped_column(String(300), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    genres: Mapped[list[str]] = mapped_column(JSON, default=list)
    tmdb_id: Mapped[str | None] = mapped_column(String(40))
    tvdb_id: Mapped[str | None] = mapped_column(String(40))


class EpgProgram(Base):
    __tablename__ = "epg_programs"
    __table_args__ = (UniqueConstraint("channel_id", "start_time", name="uq_epg_channel_start"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime)
    title: Mapped[str] = mapped_column(String(300))
    subtitle: Mapped[str | None] = mapped_column(String(300))
    description: Mapped[str | None] = mapped_column(Text)
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    show_id: Mapped[int | None] = mapped_column(ForeignKey("shows.id", ondelete="SET NULL"))
    season: Mapped[int | None] = mapped_column(Integer)
    episode: Mapped[int | None] = mapped_column(Integer)
    icon: Mapped[str | None] = mapped_column(Text)
    epg_source: Mapped[str | None] = mapped_column(String(300))
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ChannelPlan(TimestampMixin, Base):
    __tablename__ = "channel_plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), unique=True)
    mode: Mapped[str] = mapped_column(String(30), default="record_manual_only")
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    windows: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    catchup_minutes: Mapped[int] = mapped_column(Integer, default=60)
    quality_profile: Mapped[str] = mapped_column(String(20), default="original")
    retention_days: Mapped[int] = mapped_column(Integer, default=7)
    max_daily_gb: Mapped[float] = mapped_column(Float, default=0.0)
    keep_watched_days: Mapped[int] = mapped_column(Integer, default=0)
    jellyfin_publish: Mapped[bool] = mapped_column(Boolean, default=True)
    priority: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok|degraded


class RecordingJob(TimestampMixin, Base):
    __tablename__ = "recording_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)  # prevents duplicate jobs
    channel_id: Mapped[str] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), index=True)
    program_id: Mapped[int | None] = mapped_column(ForeignKey("epg_programs.id", ondelete="SET NULL"))
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("channel_plans.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(300), default="")
    start_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # queued|preparing|recording|paused|finalizing|ready|failed|cancelled
    quality_profile: Mapped[str] = mapped_column(String(20), default="original")
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    sources_used: Mapped[list[int]] = mapped_column(JSON, default=list)
    segments: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)  # [{path,source_id,start,end}]
    completeness: Mapped[str] = mapped_column(String(20), default="unknown")  # complete|partial|unknown
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    output_path: Mapped[str | None] = mapped_column(Text)
    media_id: Mapped[int | None] = mapped_column(Integer)
    manual: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)


class ImportJob(TimestampMixin, Base):
    __tablename__ = "import_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # nzb|torrent|magnet|file
    name: Mapped[str] = mapped_column(String(300))
    external_id: Mapped[str | None] = mapped_column(String(200))  # SABnzbd nzo_id / torrent infohash
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|downloading|scanning|ready|failed
    channel_id: Mapped[str | None] = mapped_column(ForeignKey("channels.id", ondelete="SET NULL"))
    program_id: Mapped[int | None] = mapped_column(ForeignKey("epg_programs.id", ondelete="SET NULL"))
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    path: Mapped[str | None] = mapped_column(Text)
    media_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)


class MediaFile(TimestampMixin, Base):
    __tablename__ = "media_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    origin: Mapped[str] = mapped_column(String(20))  # recording|import
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    codec_video: Mapped[str | None] = mapped_column(String(40))
    codec_audio: Mapped[str | None] = mapped_column(String(40))
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    channel_id: Mapped[str | None] = mapped_column(ForeignKey("channels.id", ondelete="SET NULL"), index=True)
    program_id: Mapped[int | None] = mapped_column(ForeignKey("epg_programs.id", ondelete="SET NULL"))
    show_id: Mapped[int | None] = mapped_column(ForeignKey("shows.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(300), default="")
    show_title: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str | None] = mapped_column(Text)
    air_date: Mapped[datetime | None] = mapped_column(UTCDateTime)
    topics: Mapped[list[str]] = mapped_column(JSON, default=list)
    transcript_path: Mapped[str | None] = mapped_column(Text)
    nfo_path: Mapped[str | None] = mapped_column(Text)
    thumb_path: Mapped[str | None] = mapped_column(Text)
    completeness: Mapped[str] = mapped_column(String(20), default="complete")
    status: Mapped[str] = mapped_column(String(20), default="ready")  # imported|processing|ready|failed|deleted
    watched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    keep: Mapped[bool] = mapped_column(Boolean, default=False)  # protected from retention


class ApiToken(TimestampMixin, Base):
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    role: Mapped[str] = mapped_column(String(20))  # viewer|recorder|admin
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class KV(Base):
    """Small persistent state: onboarding answers, last EPG refresh, etc."""

    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
