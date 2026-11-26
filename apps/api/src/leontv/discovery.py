"""Live source discovery: match -> probe -> explainable score -> primary + fallback bindings; failover/retirement."""

from __future__ import annotations

import difflib
import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import events
from .channels import compact, normalize
from .config import Settings
from .db import session_scope, utcnow
from .models import Channel, ChannelPlan, ChannelSourceBinding, LiveSourceCandidate, LiveSourceProvider, Source
from .netpolicy import PolicyError
from .probe import probe_source
from .providers import fetch_candidates
from .security import redact

log = logging.getLogger("leontv.discovery")

WEIGHTS = {
    "channel_match": 0.30,
    "quality": 0.20,
    "stability": 0.15,
    "latency": 0.10,
    "provider_reliability": 0.10,
    "history": 0.10,
    "codec": 0.05,
}
_NOISE = re.compile(
    r"\b(fhd|uhd|hd|sd|4k|hevc|h265|h264|1080p?|720p?|576p?|backup|nl|live|tv)\b|\[.*?\]|\(.*?\)|\|.*?\|"
)
_FOREIGN = re.compile(r"^(be|de|uk|fr|us|vl|vtm)\b|\b(be|de|uk|fr)\s*:")
GOOD_VCODEC = {"h264", "hevc", "mpeg2video", "av1"}
GOOD_ACODEC = {"aac", "ac3", "eac3", "mp2", "mp3", "opus"}
MAX_PROBES_PER_CHANNEL = 6


def channel_match(cand: dict[str, Any], ch: Channel) -> tuple[float, str]:
    tvg = (cand.get("tvg_id") or "").strip().lower()
    if tvg and ch.epg_id and tvg in {ch.epg_id.lower(), ch.id, f"{ch.id}.nl"}:
        return 1.0, "tvg-id matches EPG id"
    raw = normalize(cand.get("title") or "")
    if _FOREIGN.search(raw):
        return 0.0, "foreign-country label"
    title = normalize(_NOISE.sub(" ", raw))
    names = {normalize(ch.name), ch.id, *(ch.aliases or [])}
    if title in names or compact(title) in {n.replace(" ", "") for n in names}:
        return 0.95, "title equals channel name/alias"
    best = max((difflib.SequenceMatcher(None, compact(title), n.replace(" ", "")).ratio() for n in names), default=0)
    if best >= 0.85:
        return round(best * 0.9, 3), f"fuzzy title match {best:.2f}"
    return 0.0, "no match"


def score_candidate(
    match: float, probe: dict[str, Any], provider_trust: float, history: float | None, pinned: bool = False
) -> tuple[float, dict[str, Any]]:
    """Weighted, explainable score in [0,1]. Failed probes score 0."""
    if not probe.get("ok"):
        return 0.0, {"reason": f"probe failed: {probe.get('error', '?')}", "components": {}}
    h = probe.get("height") or 0
    quality = 1.0 if h >= 1080 else 0.75 if h >= 720 else 0.5 if h >= 540 else 0.3 if h else 0.2
    if not probe.get("video"):
        quality = 0.1  # radio/audio-only
    stability = 1.0 if probe.get("stable") else min(1.0, (probe.get("read_s") or 0) / max(probe.get("sample_s", 1), 1))
    lat = probe.get("latency_ms") or 10_000
    latency = max(0.0, min(1.0, 1 - (lat - 1000) / 9000))
    codec = 1.0 if (probe.get("video_codec") in GOOD_VCODEC and probe.get("audio_codec") in GOOD_ACODEC) else 0.6
    hist = 0.5 if history is None else history
    comp = {
        "channel_match": match,
        "quality": quality,
        "stability": round(stability, 3),
        "latency": round(latency, 3),
        "provider_reliability": provider_trust,
        "history": round(hist, 3),
        "codec": codec,
    }
    final = sum(WEIGHTS[k] * v for k, v in comp.items())
    if pinned:
        final = min(1.0, final + 0.25)
    return round(final, 4), {
        "components": comp,
        "weights": WEIGHTS,
        "pinned_bonus": 0.25 if pinned else 0.0,
        "probe": {
            k: probe.get(k)
            for k in ("width", "height", "video_codec", "audio_codec", "bitrate_kbps", "latency_ms", "stable")
        },
    }


def history_rate(src: Source | None) -> float | None:
    if src is None or (src.success_count + src.failure_count) == 0:
        return None
    return (src.success_count + 1) / (src.success_count + src.failure_count + 2)


def discover(
    channel_ids: list[str],
    settings: Settings,
    provider_names: list[str] | None = None,
    dry_run: bool = False,
    min_score: float | None = None,
    probe_seconds: float | None = None,
) -> dict[str, Any]:
    """Run discovery for channels. dry_run: probe and score, but do not change sources/bindings."""
    run_id = uuid.uuid4().hex[:12]
    min_score = settings.discovery_min_score if min_score is None else min_score
    with session_scope() as db:
        q = select(LiveSourceProvider).where(LiveSourceProvider.enabled.is_(True))
        if provider_names:
            q = q.where(LiveSourceProvider.name.in_(provider_names))
        providers = list(db.scalars(q))
        channels = [c for c in (db.get(Channel, cid) for cid in channel_ids) if c]
        manual = {
            c.id: list(
                db.scalars(
                    select(Source).where(
                        Source.channel_id == c.id, Source.enabled.is_(True), Source.health_status != "retired"
                    )
                )
            )
            for c in channels
        }
        # provider fetch once per run
        pcands: dict[int, list[dict[str, Any]]] = {}
        for p in providers:
            try:
                rows = [] if p.type in {"iptv_api", "custom_http_search_api"} else fetch_candidates(p, settings)
                p.health_status, p.last_error = "healthy", None
            except (PolicyError, OSError, ValueError, RuntimeError) as e:
                rows, p.health_status, p.last_error = [], "down", str(e)[:300]
                log.warning("provider %s failed: %s", p.name, e)
            except Exception as e:
                rows, p.health_status, p.last_error = [], "down", f"{type(e).__name__}: {e}"[:300]
            p.last_checked_at = utcnow()
            pcands[p.id] = rows
            events.emit("source_provider.checked", provider=p.name, status=p.health_status, candidates=len(rows))

        work: list[tuple[Channel, dict[str, Any]]] = []
        for ch in channels:
            found: dict[str, dict[str, Any]] = {}
            for p in providers:
                rows = pcands[p.id]
                if p.type in {"iptv_api", "custom_http_search_api"}:
                    try:
                        rows = fetch_candidates(p, settings, query=ch.name)
                    except Exception as e:
                        log.warning("search provider %s failed for %s: %s", p.name, ch.id, e)
                        rows = []
                for c in rows:
                    m, why = channel_match(c, ch)
                    if m >= 0.6 and c.get("url") and c["url"] not in found:
                        found[c["url"]] = {**c, "provider_id": p.id, "trust": p.trust, "match": m, "match_why": why}
            for s in manual[ch.id]:
                found.setdefault(
                    s.url,
                    {
                        "title": s.name,
                        "url": s.url,
                        "protocol": s.type,
                        "provider_id": s.provider_id,
                        "trust": 1.0 if s.manual else 0.8,
                        "match": 1.0,
                        "match_why": "manual source" if s.manual else "existing source",
                        "config": s.config,
                        "source_id": s.id,
                        "pinned": s.pinned,
                    },
                )
            best = sorted(found.values(), key=lambda c: (-c.get("pinned", False), -c["match"]))[:MAX_PROBES_PER_CHANNEL]
            work += [(ch, c) for c in best]
            events.emit("live_candidate.found", channel_id=ch.id, count=len(found))
        sources_by_url = {(s.channel_id, s.url): s for lst in manual.values() for s in lst}
        hist = {k: history_rate(v) for k, v in sources_by_url.items()}

    def _probe(item):
        ch, c = item
        return ch.id, c, probe_source(c["protocol"], c["url"], settings, c.get("config"), probe_seconds)

    with ThreadPoolExecutor(max_workers=max(1, settings.probe_concurrency)) as ex:
        probed = list(ex.map(_probe, work))

    result: dict[str, Any] = {"run_id": run_id, "dry_run": dry_run, "channels": {}}
    with session_scope() as db:
        for cid, c, pr in probed:
            score, detail = score_candidate(
                c["match"], pr, c["trust"], hist.get((cid, c["url"])), c.get("pinned", False)
            )
            detail["match_reason"] = c["match_why"]
            events.inc("leon_tv_live_candidate_probed_total")
            events.emit("live_candidate.probed", channel_id=cid, ok=pr.get("ok"), score=score)
            if not dry_run:  # dry-run writes nothing
                db.add(
                    LiveSourceCandidate(
                        channel_id=cid,
                        provider_id=c.get("provider_id"),
                        run_id=run_id,
                        title=str(c.get("title", ""))[:300],
                        url=c["url"],
                        protocol=c["protocol"],
                        raw={k: c.get(k) for k in ("tvg_id", "group", "hints")},
                        probe=pr,
                        probe_status="ok" if pr.get("ok") else "failed",
                        score=score,
                        score_detail=detail,
                    )
                )
            result["channels"].setdefault(cid, []).append(
                {
                    "url": c["url"],
                    "title": c.get("title"),
                    "protocol": c["protocol"],
                    "score": score,
                    "explain": detail,
                    "ok": bool(pr.get("ok")),
                }
            )
        for cid in channel_ids:
            ranked = sorted(result["channels"].get(cid, []), key=lambda r: -r["score"])
            result["channels"][cid] = ranked
            if dry_run:
                continue
            _apply_bindings(db, settings, cid, ranked, run_id, min_score, probed)
    for rows in result["channels"].values():  # result goes to API/UI: never leak tokens or passwords in URLs
        for r in rows:
            r["url"] = redact(r["url"], [])
    return result


def _apply_bindings(
    db: Session, settings: Settings, cid: str, ranked: list[dict[str, Any]], run_id: str, min_score: float, probed
) -> None:
    probe_by_url = {c["url"]: (c, pr) for pcid, c, pr in probed if pcid == cid}
    good = [r for r in ranked if r["ok"] and r["score"] >= min_score]
    now = utcnow()
    db.execute(delete(ChannelSourceBinding).where(ChannelSourceBinding.channel_id == cid))
    for rank, r in enumerate(good):
        c, pr = probe_by_url[r["url"]]
        src = db.scalar(select(Source).where(Source.channel_id == cid, Source.url == r["url"]))
        if src is None:
            src = Source(
                channel_id=cid,
                url=r["url"],
                type=c["protocol"],
                name=str(c.get("title") or "")[:200],
                provider_id=c.get("provider_id"),
                config=c.get("config") or {},
                manual=False,
            )
            db.add(src)
        src.health_status, src.last_checked_at, src.score, src.score_detail = "healthy", now, r["score"], r["explain"]
        src.measured_latency_ms, src.measured_bitrate_kbps = pr.get("latency_ms"), pr.get("bitrate_kbps")
        src.width, src.height = pr.get("width"), pr.get("height")
        src.video_codec, src.audio_codec = pr.get("video_codec"), pr.get("audio_codec")
        db.flush()
        db.add(
            ChannelSourceBinding(channel_id=cid, source_id=src.id, rank=rank, score=r["score"], last_resolved_at=now)
        )
    # manual/existing sources that failed the probe become degraded/down (not deleted)
    for r in ranked:
        if not r["ok"]:
            src = db.scalar(select(Source).where(Source.channel_id == cid, Source.url == r["url"]))
            if src:
                record_failure(db, settings, src, "probe failed", rediscover=False)
    plan = db.scalar(select(ChannelPlan).where(ChannelPlan.channel_id == cid))
    if plan:
        plan.status = "ok" if good else "degraded"
    if good:
        events.inc("leon_tv_source_resolved_total")
        events.emit("source.resolved", channel_id=cid, url_count=len(good), score=good[0]["score"], run_id=run_id)
    else:
        events.emit("source.failed", channel_id=cid, reason="no candidate above min_score", run_id=run_id)


def ordered_sources(db: Session, channel_id: str, exclude: set[int] | None = None) -> list[Source]:
    """Primary first, then fallbacks; skips retired/disabled sources."""
    exclude = exclude or set()
    rows = db.execute(
        select(Source)
        .join(ChannelSourceBinding, ChannelSourceBinding.source_id == Source.id)
        .where(ChannelSourceBinding.channel_id == channel_id)
        .order_by(ChannelSourceBinding.rank)
    )
    return [s for (s,) in rows if s.enabled and s.health_status != "retired" and s.id not in exclude]


def record_success(db: Session, src: Source) -> None:
    src.success_count += 1
    src.consecutive_failures = 0
    src.last_success_at = utcnow()
    src.health_status = "healthy"


def record_failure(db: Session, settings: Settings, src: Source, reason: str, rediscover: bool = True) -> bool:
    """Returns True if the source got retired."""
    src.failure_count += 1
    src.consecutive_failures += 1
    src.last_failure_at = utcnow()
    src.health_status = "down" if src.consecutive_failures >= 2 else "degraded"
    stale = src.last_success_at is not None and utcnow() - src.last_success_at > timedelta(
        hours=settings.source_stale_hours
    )
    if src.consecutive_failures >= settings.source_retire_failures or (stale and src.consecutive_failures >= 2):
        if src.pinned:
            return False  # user pinned: never auto-retire
        src.health_status, src.retired_reason = "retired", reason
        db.execute(delete(ChannelSourceBinding).where(ChannelSourceBinding.source_id == src.id))
        events.emit("source.retired", channel_id=src.channel_id, source_id=src.id, reason=reason)
        if rediscover:
            from .models import KV

            kv = db.get(KV, "rediscover") or KV(key="rediscover", value=[])
            kv.value = sorted({*kv.value, src.channel_id})
            db.merge(kv)
        return True
    events.emit("source.failed", channel_id=src.channel_id, source_id=src.id, reason=reason)
    return False
