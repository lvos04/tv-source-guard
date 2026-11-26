"""Live capture engine: FFmpeg segments per source, failover, pause/resume, restart recovery, finalization.

State lives in the DB (job.segments), so a restart resumes a running job and records the gap.
"""

from __future__ import annotations

import logging
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from . import events
from .config import Settings
from .db import session_scope, utcnow
from .discovery import ordered_sources, record_failure, record_success
from .media import publish_media
from .models import EpgProgram, MediaFile, RecordingJob, Source
from .netpolicy import PolicyError
from .probe import input_args, limit_child

log = logging.getLogger("leontv.recorder")

ACTIVE = ("preparing", "recording", "paused", "finalizing")
START_TOLERANCE_S = 30  # startup latency that still counts as "complete"
GAP_TOLERANCE_S = 5
PROFILE_ARGS = {
    "original": (["-map", "0:v?", "-map", "0:a?", "-map", "0:s?", "-c", "copy"], "mkv"),
    "1080p": (
        [
            "-map",
            "0:v?",
            "-map",
            "0:a?",
            "-vf",
            "scale=-2:'min(1080,ih)'",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-b:v",
            "8000k",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
        ],
        "mp4",
    ),
    "720p": (
        [
            "-map",
            "0:v?",
            "-map",
            "0:a?",
            "-vf",
            "scale=-2:'min(720,ih)'",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-b:v",
            "4000k",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
        ],
        "mp4",
    ),
    "audio_only": (["-vn", "-map", "0:a?", "-c:a", "aac", "-b:a", "192k"], "m4a"),
}


def compute_gaps(start: datetime, end: datetime, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gaps between planned [start,end] and recorded segments (ISO times in segments)."""
    segs = sorted(
        (datetime.fromisoformat(s["start"]), datetime.fromisoformat(s.get("end") or s["start"]), s.get("reason_after"))
        for s in segments
        if s.get("bytes", 1) > 0
    )
    gaps = []
    cursor, tol = start, timedelta(seconds=START_TOLERANCE_S)
    for s_start, s_end, _ in segs:
        if s_start - cursor > tol:
            gaps.append(
                {
                    "from": cursor.isoformat(),
                    "to": s_start.isoformat(),
                    "seconds": round((s_start - cursor).total_seconds()),
                }
            )
        cursor = max(cursor, s_end)
        tol = timedelta(seconds=GAP_TOLERANCE_S)
    if end - cursor > timedelta(seconds=10):
        gaps.append(
            {"from": cursor.isoformat(), "to": end.isoformat(), "seconds": round((end - cursor).total_seconds())}
        )
    return gaps


class _JobThread(threading.Thread):
    def __init__(self, rec: Recorder, job_id: int, paused: bool = False):
        super().__init__(name=f"rec-{job_id}", daemon=True)
        self.rec, self.job_id = rec, job_id
        self.stop_ev, self.pause_ev = threading.Event(), threading.Event()
        if paused:
            self.pause_ev.set()
        self.proc: subprocess.Popen | None = None

    def _update(self, **kw) -> RecordingJob:
        with session_scope() as db:
            job = db.get(RecordingJob, self.job_id)
            for k, v in kw.items():
                setattr(job, k, v)
            return job

    def _terminate(self) -> None:
        p = self.proc
        if p and p.poll() is None:
            p.send_signal(signal.SIGINT)  # lets FFmpeg flush the segment
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()

    def run(self) -> None:
        try:
            self._record()
            if not self.rec.shutting_down:
                self.rec.finalize(self.job_id)
        except Exception as e:
            log.exception("recording job %s crashed", self.job_id)
            self._update(status="failed", error=f"{type(e).__name__}: {e}"[:500])
            events.emit("recording.failed", job_id=self.job_id, error=str(e)[:200])
        finally:
            self.rec.forget(self.job_id)

    def _record(self) -> None:
        s = self.rec.settings
        segdir = s.tmp_dir / f"job-{self.job_id}"
        segdir.mkdir(parents=True, exist_ok=True)
        failed_now: set[int] = set()
        backoff = 5.0
        while not self.stop_ev.is_set():
            if self.pause_ev.is_set():
                self._update(status="paused")
                while self.pause_ev.is_set() and not self.stop_ev.is_set():
                    time.sleep(0.5)
                    if utcnow() >= self._update().end_at:
                        return
                continue
            with session_scope() as db:
                job = db.get(RecordingJob, self.job_id)
                end_at, channel_id, segments = job.end_at, job.channel_id, list(job.segments or [])
                sources = ordered_sources(db, channel_id, exclude=failed_now)
                src = sources[0] if sources else None
                src_info = (src.id, src.type, src.url, dict(src.config or {})) if src else None
            now = utcnow()
            remaining = (end_at - now).total_seconds()
            if remaining <= 1:
                return
            if src_info is None:
                if failed_now:
                    failed_now.clear()  # every source failed once: back off, then retry all
                self._update(status="recording", error="no working source; retrying")
                events.emit("recording.waiting_source", job_id=self.job_id, channel_id=channel_id)
                self.stop_ev.wait(min(backoff, max(remaining - 1, 0.1)))
                backoff = min(backoff * 2, 60)
                continue
            sid, stype, url, cfg = src_info
            seg = segdir / f"seg-{len(segments):03d}.ts"
            try:
                args_in = input_args(stype, url, s, cfg)
            except PolicyError as e:
                with session_scope() as db:
                    record_failure(db, s, db.get(Source, sid), f"policy: {e}")
                failed_now.add(sid)
                continue
            cmd = [
                shutil.which("ffmpeg") or "ffmpeg",
                "-hide_banner",
                "-nostats",
                "-loglevel",
                "error",
                "-y",
                *args_in,
                "-t",
                f"{remaining:.1f}",
                "-map",
                "0:v?",
                "-map",
                "0:a?",
                "-c",
                "copy",
                "-f",
                "mpegts",
                str(seg),
            ]
            seg_rec = {"path": str(seg), "source_id": sid, "start": now.isoformat()}
            sources_used = sorted({*self._update().sources_used, sid})
            self._update(
                status="recording", source_id=sid, segments=[*segments, seg_rec], sources_used=sources_used, error=None
            )
            if len(segments) == 0:
                events.inc("leon_tv_recording_started_total")
                events.emit("recording.started", job_id=self.job_id, channel_id=channel_id, source_id=sid)
            self.proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, preexec_fn=limit_child
            )
            interrupted = False
            while self.proc.poll() is None:
                if self.stop_ev.wait(0.5) or self.pause_ev.is_set():
                    interrupted = True
                    self._terminate()
                    break
            rc = self.proc.wait()
            err = (self.proc.stderr.read() if self.proc.stderr else b"").decode(errors="replace")[-300:]
            seg_end = utcnow()
            size = seg.stat().st_size if seg.exists() else 0
            seg_rec.update(end=seg_end.isoformat(), bytes=size, rc=rc)
            with session_scope() as db:
                job = db.get(RecordingJob, self.job_id)
                job.segments = [*segments, seg_rec]
                srcrow = db.get(Source, sid)
                early = (end_at - seg_end).total_seconds() > GAP_TOLERANCE_S
                if interrupted:
                    seg_rec["reason_after"] = "stopped" if self.stop_ev.is_set() else "paused"
                elif early or size == 0:
                    seg_rec["reason_after"] = f"source failed: {err.strip()[:200] or f'rc={rc}'}"
                    job.attempts += 1
                    record_failure(db, s, srcrow, f"recording stream ended early (rc={rc})")
                    failed_now.add(sid)
                    events.emit("recording.failover", job_id=self.job_id, channel_id=channel_id, from_source=sid)
                else:
                    record_success(db, srcrow)
                job.segments = [*segments, seg_rec]
            if not interrupted and not (end_at - seg_end).total_seconds() > GAP_TOLERANCE_S and size > 0:
                return
            backoff = 5.0 if size > 0 else backoff


class Recorder:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.threads: dict[int, _JobThread] = {}
        self.lock = threading.Lock()
        self.shutting_down = False

    def forget(self, job_id: int) -> None:
        with self.lock:
            self.threads.pop(job_id, None)

    def running(self) -> list[int]:
        with self.lock:
            return list(self.threads)

    def _spawn(self, job_id: int, paused: bool = False) -> None:
        with self.lock:
            if job_id in self.threads:
                return
            t = _JobThread(self, job_id, paused)
            self.threads[job_id] = t
        t.start()

    def storage_ok(self) -> tuple[bool, str]:
        s = self.settings
        free = shutil.disk_usage(s.recordings_dir).free / 1e9
        if free < s.min_free_gb:
            return False, f"only {free:.1f} GB free (min_free_gb={s.min_free_gb})"
        if s.storage_budget_gb:
            with session_scope() as db:
                used = (
                    db.scalar(
                        select(func.coalesce(func.sum(MediaFile.size_bytes), 0)).where(MediaFile.status != "deleted")
                    )
                    / 1e9
                )
            if used >= s.storage_budget_gb:
                return False, f"storage budget reached ({used:.1f}/{s.storage_budget_gb} GB)"
        return True, ""

    def tick(self, now: datetime | None = None) -> dict[str, int]:
        """Start due jobs (also programmes already in progress), fail missed ones."""
        now = now or utcnow()
        started = missed = 0
        with session_scope() as db:
            due = list(
                db.scalars(
                    select(RecordingJob)
                    .where(RecordingJob.status == "queued", RecordingJob.start_at <= now)
                    .order_by(RecordingJob.start_at)
                )
            )
            for job in due:
                if job.end_at <= now:
                    job.status, job.error = "failed", "missed (not started before end)"
                    missed += 1
                    events.inc("leon_tv_recording_failed_total")
        for job in due:
            if job.end_at <= now:
                continue
            if len(self.running()) >= self.settings.max_concurrent_recordings:
                break
            ok, why = self.storage_ok()
            if not ok:
                with session_scope() as db:
                    j = db.get(RecordingJob, job.id)
                    j.error = why  # stays queued; retried next tick while the programme runs
                events.emit("recording.blocked", job_id=job.id, reason=why)
                continue
            with session_scope() as db:
                j = db.get(RecordingJob, job.id)
                if j.status != "queued":
                    continue
                j.status = "preparing"
            self._spawn(job.id)
            started += 1
        return {"started": started, "missed": missed}

    def recover(self) -> int:
        """After a restart: continue jobs that were running; finalize those already past their end."""
        n = 0
        now = utcnow()
        with session_scope() as db:
            jobs = list(db.scalars(select(RecordingJob).where(RecordingJob.status.in_(ACTIVE))))
            for job in jobs:
                segs = list(job.segments or [])
                for sg in segs:
                    if not sg.get("end"):
                        p = Path(sg["path"])
                        sg["end"] = (
                            datetime.fromtimestamp(p.stat().st_mtime, tz=now.tzinfo)
                            if p.exists()
                            else datetime.fromisoformat(sg["start"])
                        ).isoformat()
                        sg["bytes"] = p.stat().st_size if p.exists() else 0
                        sg["reason_after"] = "restart"
                job.segments = segs
        for job in jobs:
            n += 1
            if job.status == "finalizing" or job.end_at <= now:
                threading.Thread(target=self.finalize, args=(job.id,), daemon=True).start()
            else:
                self._spawn(job.id, paused=job.status == "paused")
        if n:
            events.emit("recording.recovered", jobs=n)
        return n

    def control(self, job_id: int, action: str) -> str:
        with self.lock:
            t = self.threads.get(job_id)
        with session_scope() as db:
            job = db.get(RecordingJob, job_id)
            if job is None:
                raise KeyError(job_id)
            if action == "cancel" and job.status == "queued":
                job.status = "cancelled"
                return job.status
            if t is None:
                raise ValueError(f"job is {job.status}, not running")
        if action == "pause":
            t.pause_ev.set()
        elif action == "resume":
            t.pause_ev.clear()
        elif action in {"stop", "cancel"}:
            with session_scope() as db:
                job = db.get(RecordingJob, job_id)
                now = utcnow()
                if job.end_at - now > timedelta(seconds=GAP_TOLERANCE_S):  # early stop stays visible as a gap
                    job.gaps = [
                        {
                            "from": now.isoformat(),
                            "to": job.end_at.isoformat(),
                            "seconds": round((job.end_at - now).total_seconds()),
                            "reason": "stopped",
                        }
                    ]
                job.end_at = min(job.end_at, now)  # stop = finish now and keep what we have
            t.stop_ev.set()
        else:
            raise ValueError("action must be pause|resume|stop|cancel")
        return action

    def shutdown(self) -> None:
        """Process exit: stop FFmpeg but keep jobs active so recover() resumes them."""
        self.shutting_down = True
        with self.lock:
            threads = list(self.threads.values())
        for t in threads:
            t.stop_ev.set()
        for t in threads:
            t.join(timeout=15)

    # ---- finalization ------------------------------------------------------------------------------------
    def finalize(self, job_id: int) -> None:
        s = self.settings
        with session_scope() as db:
            job = db.get(RecordingJob, job_id)
            if job.status in {"ready", "failed", "cancelled"}:
                return
            job.status = "finalizing"
            segs = [sg for sg in job.segments or [] if Path(sg["path"]).exists() and Path(sg["path"]).stat().st_size]
            gaps = compute_gaps(job.start_at, job.end_at, job.segments or [])
            gaps += [g for g in job.gaps or [] if g.get("reason") == "stopped"]
            completeness = "complete" if not gaps else "partial"
            job.gaps, job.completeness = gaps, completeness
            profile, title, channel_id = job.quality_profile, job.title, job.channel_id
            start_at, program_id = job.start_at, job.program_id
        if not segs:
            self._fail(job_id, "no media recorded")
            return
        args, ext = PROFILE_ARGS.get(profile, PROFILE_ARGS["original"])
        segdir = Path(segs[0]["path"]).parent
        out = segdir / f"final.{ext}"
        lst = segdir / "concat.txt"
        lst.write_text("".join("file '{}'\n".format(sg["path"].replace("'", "'\\''")) for sg in segs))
        cmd = [
            shutil.which("ffmpeg") or "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-protocol_whitelist",
            "file",
            "-i",
            str(lst),
            *args,
            str(out),
        ]
        r = subprocess.run(
            cmd, capture_output=True, timeout=6 * 3600, preexec_fn=limit_child, check=False, stdin=subprocess.DEVNULL
        )
        if r.returncode != 0 or not out.exists() or out.stat().st_size == 0:
            # mixed sources can break concat: keep the longest segment rather than nothing
            biggest = max(segs, key=lambda sg: Path(sg["path"]).stat().st_size)
            cmd2 = [
                shutil.which("ffmpeg") or "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-protocol_whitelist",
                "file",
                "-i",
                biggest["path"],
                *args,
                str(out),
            ]
            r = subprocess.run(
                cmd2,
                capture_output=True,
                timeout=6 * 3600,
                preexec_fn=limit_child,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            if r.returncode != 0:
                self._fail(job_id, "finalize failed: " + r.stderr.decode(errors="replace")[-300:])
                return
            completeness = "partial"
        try:
            with session_scope() as db:
                prog = db.get(EpgProgram, program_id) if program_id else None
                show = prog.title if prog else None
                mf = publish_media(
                    db,
                    s,
                    out,
                    origin="recording",
                    channel_id=channel_id,
                    program=prog,
                    title=(prog.subtitle or prog.title) if prog else title,
                    start=start_at,
                    move=True,
                    completeness=completeness,
                    show_title=show,
                )
                job = db.get(RecordingJob, job_id)
                job.status, job.output_path, job.media_id, job.completeness = "ready", mf.path, mf.id, completeness
                mid = mf.id
        except Exception as e:
            log.exception("publish failed for job %s", job_id)
            self._fail(job_id, f"publish failed: {e}")
            return
        shutil.rmtree(segdir, ignore_errors=True)
        events.inc("leon_tv_recording_completed_total")
        events.emit("recording.completed", job_id=job_id, media_id=mid, completeness=completeness)

    def _fail(self, job_id: int, error: str) -> None:
        with session_scope() as db:
            job = db.get(RecordingJob, job_id)
            job.status, job.error = "failed", error[:500]
        events.inc("leon_tv_recording_failed_total")
        events.emit("recording.failed", job_id=job_id, error=error[:200])
