"""Auto-start flow, startup cycle (resume after restart) and the background scheduler."""

from __future__ import annotations

import logging
import shutil
import threading
import time
from datetime import timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai, epg, events, importer, planner, retention
from .channels import all_channels, resolve_one, resolve_text, seed_channels
from .config import Settings
from .db import session_scope, utcnow
from .discovery import discover
from .live import LiveManager
from .models import KV, Channel, ChannelPlan, ChannelRequest, ChannelSourceBinding, MediaFile, RecordingJob
from .providers import sync_provider_file
from .recorder import Recorder

log = logging.getLogger("leontv.orchestrator")


class Engine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.recorder = Recorder(settings)
        self.live = LiveManager(settings)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: dict[str, float] = {}
        self.started_at = utcnow()

    # ---- desired channels ----------------------------------------------------------------------------------
    def request_channels(self, db: Session, names: list[str] | None = None, text: str | None = None) -> dict[str, Any]:
        """Resolve names/natural language; store requests (resolved, ambiguous, unknown) so they survive restarts."""
        channels = all_channels(db)
        if text:
            res = resolve_text(text, channels)
            resolved, ambiguous, unknown, intents = res.resolved, res.ambiguous, res.unknown, res.intents
        else:
            resolved, ambiguous, unknown, intents = [], [], [], {}
            for n in names or []:
                status, opts = resolve_one(n, channels)
                if status == "resolved":
                    resolved.append({"input": n, "channel_id": opts[0]["id"], "name": opts[0]["name"], "via": "name"})
                elif status == "ambiguous":
                    ambiguous.append({"input": n, "options": opts})
                else:
                    unknown.append(n)
        for r in resolved:
            self._upsert_request(db, r["input"], "resolved", r["channel_id"], [])
            events.inc("leon_tv_channel_resolved_total")
            events.emit("channel.resolved", input=r["input"], channel_id=r["channel_id"])
        for a in ambiguous:
            self._upsert_request(db, a["input"], "ambiguous", None, a["options"])
        for u in unknown:
            self._upsert_request(db, u, "unknown", None, [])
        events.emit("channel_request.created", resolved=len(resolved), ambiguous=len(ambiguous), unknown=len(unknown))
        return {"resolved": resolved, "ambiguous": ambiguous, "unknown": unknown, "intents": intents}

    @staticmethod
    def _upsert_request(db: Session, name: str, status: str, cid: str | None, options: list) -> ChannelRequest:
        row = db.scalar(select(ChannelRequest).where(func.lower(ChannelRequest.requested_name) == name.lower()))
        if row is None:
            row = ChannelRequest(requested_name=name[:200])
            db.add(row)
        row.status, row.resolved_channel_id, row.options, row.active = status, cid, options, True
        db.flush()
        return row

    @staticmethod
    def choose(db: Session, request_id: int, channel_id: str) -> ChannelRequest:
        row = db.get(ChannelRequest, request_id)
        if row is None or db.get(Channel, channel_id) is None:
            raise KeyError("unknown request or channel")
        row.status, row.resolved_channel_id, row.options = "resolved", channel_id, []
        return row

    @staticmethod
    def desired_channel_ids(db: Session) -> list[str]:
        return list(
            dict.fromkeys(
                db.scalars(
                    select(ChannelRequest.resolved_channel_id).where(
                        ChannelRequest.active.is_(True),
                        ChannelRequest.status == "resolved",
                        ChannelRequest.resolved_channel_id.is_not(None),
                    )
                )
            )
        )

    # ---- plans -----------------------------------------------------------------------------------------------
    @staticmethod
    def upsert_plan(db: Session, channel_id: str, data: dict[str, Any]) -> ChannelPlan:
        planner.validate_plan(data)
        plan = db.scalar(select(ChannelPlan).where(ChannelPlan.channel_id == channel_id))
        if plan is None:
            plan = ChannelPlan(channel_id=channel_id)
            db.add(plan)
        for k in (
            "mode",
            "categories",
            "windows",
            "catchup_minutes",
            "quality_profile",
            "retention_days",
            "max_daily_gb",
            "keep_watched_days",
            "jellyfin_publish",
            "priority",
            "enabled",
        ):
            if k in data and data[k] is not None:
                setattr(plan, k, data[k])
        db.flush()
        return plan

    # ---- auto start ----------------------------------------------------------------------------------------
    def auto_start(self, body: dict[str, Any]) -> dict[str, Any]:
        dry = bool(body.get("dry_run"))
        plan_data = {
            "mode": body.get("plan_mode", "record_all"),
            "quality_profile": body.get("quality_profile", "original"),
            "retention_days": body.get("retention_days", 7),
            "jellyfin_publish": body.get("publish_to_jellyfin", True),
        }
        for k in ("categories", "windows", "catchup_minutes", "max_daily_gb"):
            if k in body:
                plan_data[k] = body[k]
        planner.validate_plan(plan_data)
        with session_scope() as db:
            if dry:
                res = self._resolve_readonly(db, body)
            else:
                res = self.request_channels(db, names=body.get("channels"), text=body.get("text"))
            if res["intents"].get("plan_mode") and "plan_mode" not in body:
                plan_data["mode"] = res["intents"]["plan_mode"]
            cids = [r["channel_id"] for r in res["resolved"]]
        disc = discover(
            cids,
            self.settings,
            body.get("providers"),
            dry_run=dry,
            min_score=body.get("min_score"),
            probe_seconds=body.get("probe_seconds"),
        )
        out: dict[str, Any] = {
            "status": "dry_run" if dry else "started",
            "resolved_channels": cids,
            "ambiguous": res["ambiguous"],
            "unknown": res["unknown"],
            "source_resolution": [
                {
                    "channel_id": c,
                    "best": (disc["channels"].get(c) or [None])[0],
                    "fallbacks": max(0, len([r for r in disc["channels"].get(c, []) if r["ok"]]) - 1),
                }
                for c in cids
            ],
        }
        with session_scope() as db:
            if dry:
                plans = [
                    ChannelPlan(
                        channel_id=c,
                        id=None,
                        enabled=True,
                        categories=[],
                        windows=[],
                        catchup_minutes=plan_data.get("catchup_minutes", 60),
                        max_daily_gb=0,
                        **{k: v for k, v in plan_data.items() if k in {"mode", "quality_profile", "retention_days"}},
                    )
                    for c in cids
                ]
                out["plan_preview"] = planner.dry_run(db, self.settings, plans, days=float(body.get("days", 1)))
                for c in out["source_resolution"]:  # dry-run discovery did not persist: show its pick
                    pc = next(x for x in out["plan_preview"]["channels"] if x["channel_id"] == c["channel_id"])
                    pc["source"] = c["best"]
                db.expunge_all()
                return out
            for c in cids:
                self.upsert_plan(db, c, plan_data)
            out["plans_created"] = len(cids)
            out["jobs"] = planner.sync_jobs(db, self.settings, channel_ids=cids)
        out["recordings_started"] = self.recorder.tick()["started"]
        out["jellyfin_publish"] = bool(plan_data["jellyfin_publish"])
        if out["jellyfin_publish"]:
            out["jellyfin"] = self.publish_jellyfin()
        with session_scope() as db:
            db.merge(KV(key="onboarding_done", value=True))
        return out

    @staticmethod
    def _resolve_readonly(db: Session, body: dict[str, Any]) -> dict[str, Any]:
        channels = all_channels(db)
        if body.get("text"):
            r = resolve_text(body["text"], channels)
            return {"resolved": r.resolved, "ambiguous": r.ambiguous, "unknown": r.unknown, "intents": r.intents}
        out: dict[str, Any] = {"resolved": [], "ambiguous": [], "unknown": [], "intents": {}}
        for n in body.get("channels") or []:
            st, opts = resolve_one(n, channels)
            if st == "resolved":
                out["resolved"].append({"input": n, "channel_id": opts[0]["id"], "name": opts[0]["name"]})
            elif st == "ambiguous":
                out["ambiguous"].append({"input": n, "options": opts})
            else:
                out["unknown"].append(n)
        return out

    # ---- Jellyfin --------------------------------------------------------------------------------------------
    def publish_jellyfin(self) -> dict[str, Any]:
        """Files are already in the library folder; optionally ask Jellyfin to rescan (user-configured)."""
        jf = self.settings.jellyfin
        res: dict[str, Any] = {"library_path": str(self.settings.recordings_dir), "scan": "not configured"}
        if jf.get("url") and jf.get("api_key"):
            try:
                r = httpx.post(
                    f"{jf['url'].rstrip('/')}/Library/Refresh",
                    timeout=10,
                    headers={"X-Emby-Token": self.settings.secret(jf["api_key"])},
                )
                res["scan"] = "requested" if r.status_code < 300 else f"http {r.status_code}"
            except httpx.HTTPError as e:
                res["scan"] = f"error: {type(e).__name__}"
        events.emit("jellyfin.published", **res)
        return res

    # ---- startup + scheduler -------------------------------------------------------------------------------
    def startup(self) -> dict[str, Any]:
        """Auto-resolve cycle (plan §16.1). Resumes everything persisted before a restart."""
        s = self.settings
        with session_scope() as db:
            seeded = seed_channels(db, s.config_dir / "channels.json")
            providers = sync_provider_file(db, s)
        epg_res = epg.refresh_all(s, force=True)
        recovered = self.recorder.recover()
        stale = self.stale_channels()
        disc = discover(stale, s) if stale else None
        with session_scope() as db:
            jobs = planner.sync_jobs(db, s)
        tick = self.recorder.tick()
        res = {
            "seeded": seeded,
            "providers": providers,
            "epg": epg_res,
            "recovered": recovered,
            "rediscovered": stale,
            "jobs": jobs,
            "started": tick,
            "discovery_run": disc and disc["run_id"],
        }
        events.emit("app.started", **{k: v for k, v in res.items() if k != "epg"})
        return res

    def stale_channels(self) -> list[str]:
        """Channels with a plan or request but no binding, or whose binding is older than source_stale_hours."""
        cutoff = utcnow() - timedelta(hours=self.settings.source_stale_hours)
        with session_scope() as db:
            wanted = set(self.desired_channel_ids(db)) | set(
                db.scalars(
                    select(ChannelPlan.channel_id).where(ChannelPlan.enabled.is_(True), ChannelPlan.mode != "never")
                )
            )
            fresh = set(
                db.scalars(
                    select(ChannelSourceBinding.channel_id).where(ChannelSourceBinding.last_resolved_at > cutoff)
                )
            )
            kv = db.get(KV, "rediscover")
            flagged = set(kv.value) if kv else set()
            if kv:
                db.delete(kv)
        return sorted((wanted - fresh) | (flagged & wanted))

    def start(self) -> None:
        if self.settings.enable_scheduler and self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)
        self.recorder.shutdown()
        self.live.shutdown()

    def _every(self, name: str, seconds: float) -> bool:
        now = time.monotonic()
        if now - self._last.get(name, -1e12) >= seconds:
            self._last[name] = now
            return True
        return False

    def _loop(self) -> None:
        try:
            self.startup()
        except Exception:
            log.exception("startup cycle failed")
        while not self._stop.wait(self.settings.scheduler_interval_s):
            try:
                self.tick_once()
            except Exception:
                log.exception("scheduler tick failed")
                events.inc("leon_tv_worker_failures_total")

    def tick_once(self) -> None:
        s = self.settings
        self.recorder.tick()
        self.live.reap()
        if self._every("imports", 30):
            importer.poll_jobs(s)
        if self._every("plans", 300):
            with session_scope() as db:
                planner.sync_jobs(db, s)
        if self._every("epg", 600) and epg.refresh_all(s):
            with session_scope() as db:
                planner.sync_jobs(db, s)
        if self._every("rediscover", 600):
            stale = self.stale_channels()
            if stale:
                discover(stale, s)
        if self._every("retention", 1800):
            with session_scope() as db:
                retention.apply_retention(db, s)
        if s.ai.get("transcribe_url") and self._every("transcribe", 600):
            with session_scope() as db:
                ai.transcribe_pending(s, db)
        if self._every("gauges", 60):
            self.update_gauges()

    def update_gauges(self) -> None:
        with session_scope() as db:
            used = db.scalar(
                select(func.coalesce(func.sum(MediaFile.size_bytes), 0)).where(MediaFile.status != "deleted")
            )
            queued = db.scalar(select(func.count()).select_from(RecordingJob).where(RecordingJob.status == "queued"))
        events.set_gauge("leon_tv_storage_used_bytes", float(used or 0))
        events.set_gauge("leon_tv_disk_free_bytes", float(shutil.disk_usage(self.settings.recordings_dir).free))
        events.set_gauge("leon_tv_queue_depth", float(queued or 0))
        events.set_gauge("leon_tv_recordings_active", float(len(self.recorder.running())))
