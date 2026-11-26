"""Local end-to-end: fresh install -> channel request -> source search -> FFprobe -> scoring/fallback -> XMLTV plan
-> immediate recording -> media file with metadata -> Jellyfin export. Plus dry-run, dedupe, restart, failover,
retention. Every source is a synthetic HLS stream on 127.0.0.1 (no external endpoints).
"""

from __future__ import annotations

import time
from datetime import timedelta
from pathlib import Path

from conftest import make_settings, needs_ffmpeg, now_utc, wait_for, xmltv
from fastapi.testclient import TestClient
from leontv.db import session_scope
from leontv.main import create_app
from leontv.models import ChannelPlan, LiveSourceCandidate, MediaFile, RecordingJob, Source
from sqlalchemy import func, select

pytestmark = needs_ffmpeg


def _client(settings):
    app = create_app(settings, start_scheduler=False)
    c = TestClient(app)
    c.__enter__()
    c.headers["Authorization"] = f"Bearer {app.state.admin_token}"
    return c


def _setup_sources(settings, hls, *, primary="npo1-a", backup="npo1-b"):
    a = hls.start(primary, size="1280x720")
    b = hls.start(backup, size="640x360")
    m3u = settings.config_dir / "lijst.m3u"
    m3u.write_text(
        "#EXTM3U\n"
        f'#EXTINF:-1 tvg-id="npo1.nl" group-title="NL",NPO 1 HD\n{a}\n'
        f'#EXTINF:-1 group-title="NL",NPO 1 backup\n{b}\n'
        f'#EXTINF:-1 group-title="BE",BE: NPO 1\n{b}?be\n'
        f'#EXTINF:-1 tvg-id="rtl4.nl",RTL 4\n{b}?rtl\n'
    )
    return m3u


def _counts():
    with session_scope() as db:
        return {
            m.__name__: db.scalar(select(func.count()).select_from(m))
            for m in (ChannelPlan, RecordingJob, Source, LiveSourceCandidate, MediaFile)
        }


def test_full_flow(settings, hls):
    c = _client(settings)
    # 1. fresh install: health, auth
    assert c.get("/healthz").json() == {"status": "ok"}
    assert c.get("/readyz").status_code == 200
    assert TestClient(c.app).get("/api/v1/channels").status_code == 401
    assert c.get("/api/v1/auto/status").json()["onboarding_done"] is False
    assert len(c.get("/api/v1/channels").json()) >= 40

    # 2. provider (user-configured, local file) + EPG with a programme that is already running
    m3u = _setup_sources(settings, hls)
    r = c.post(
        "/api/v1/live-source-providers", json={"name": "lokaal", "type": "m3u_list", "config": {"path": str(m3u)}}
    )
    assert r.status_code == 201, r.text
    now = now_utc()
    epg = xmltv(
        [
            ("npo1.nl", "Testjournaal", now - timedelta(minutes=5), now + timedelta(seconds=25), "Nieuws"),
            ("npo1.nl", "Na het journaal", now + timedelta(seconds=25), now + timedelta(hours=1), "Amusement"),
        ],
        {"npo1.nl": "NPO 1"},
    )
    r = c.post("/api/v1/epg/import", files={"file": ("gids.xml", epg, "application/xml")})
    assert r.status_code == 200, r.text
    assert r.json()["programmes"] >= 2

    # 3. dry-run: shows source choice and planned recordings, writes nothing
    before = _counts()
    r = c.post("/api/v1/auto/start", json={"text": "NPO 1, neem alles op", "dry_run": True, "probe_seconds": 2})
    assert r.status_code == 200, r.text
    dry = r.json()
    assert dry["status"] == "dry_run" and dry["resolved_channels"] == ["npo1"]
    best = dry["source_resolution"][0]["best"]
    assert best and best["ok"] and "npo1-a" in best["url"]  # 720p primary beats 360p backup
    assert dry["plan_preview"]["channels"][0]["recordings"] >= 1
    assert _counts() == before
    assert c.get("/api/v1/recordings").json() == []

    # 4. real start: request -> discovery (FFprobe) -> scoring + fallback -> plan -> immediate recording
    r = c.post("/api/v1/auto/start", json={"text": "NPO 1, neem alles op en zet het in Jellyfin", "probe_seconds": 2})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["status"] == "started" and res["recordings_started"] >= 1
    assert res["source_resolution"][0]["fallbacks"] >= 1
    srcs = c.get("/api/v1/channels/npo1/sources").json()
    ranked = [s for s in srcs if s["rank"] is not None]
    assert ranked[0]["rank"] == 0 and "npo1-a" in ranked[0]["url"]
    assert ranked[0]["explain"]["components"]["channel_match"] == 1.0  # tvg-id match, explained
    assert not any("?be" in s["url"] for s in srcs)  # foreign label never became a source
    assert c.get("/api/v1/channels/npo1/plan").json()["mode"] == "record_all"

    # 5. the running programme is recorded and published with metadata
    def done():
        jobs = [j for j in c.get("/api/v1/recordings").json() if j["title"] == "Testjournaal"]
        return jobs and jobs[0]["status"] in {"ready", "failed"} and jobs[0]

    job = wait_for(done, timeout=120)
    assert job["status"] == "ready", job
    assert job["completeness"] in {"complete", "partial"}
    media = c.get(f"/api/v1/media/{job['media_id']}").json()
    path = Path(media["stream_url"] and _media_path(job["media_id"]))
    assert path.is_file() and path.stat().st_size > 50_000
    assert path.is_relative_to(settings.recordings_dir)
    nfo = path.with_suffix(".nfo").read_text()
    assert "<episodedetails>" in nfo and "Testjournaal" in nfo
    assert (path.parent.parent / "tvshow.nfo").exists()
    assert c.get(media["stream_url"]).status_code == 200
    assert c.get(media["stream_url"].replace("sig=", "sig=x")).status_code == 403
    assert any(h["id"] == media["id"] for h in c.get("/api/v1/search", params={"q": "testjournaal"}).json())

    # 6. Jellyfin export: M3U tuner + XMLTV guide, token-protected
    tok = c.headers["Authorization"][7:]
    m3u_out = TestClient(c.app).get("/api/v1/jellyfin/live.m3u", params={"token": tok}).text
    assert 'tvg-id="npo1"' in m3u_out and "/live/npo1/index.m3u8?token=" in m3u_out
    assert TestClient(c.app).get("/api/v1/jellyfin/live.m3u").status_code == 401
    guide = c.get("/api/v1/jellyfin/xmltv.xml").text
    assert 'channel="npo1"' in guide and "Na het journaal" in guide
    assert c.get("/api/v1/jellyfin/channels").json()["channels"][0]["id"] == "npo1"

    # 7. live HLS restream on the LAN
    r = TestClient(c.app).get("/live/npo1/index.m3u8", params={"token": tok})
    assert r.status_code == 200 and "#EXTINF" in r.text
    seg = next(line for line in r.text.splitlines() if line and not line.startswith("#"))
    assert TestClient(c.app).get(f"/live/npo1/{seg}").status_code == 200
    assert TestClient(c.app).get("/live/npo1/../../config/admin_token", params={"token": tok}).status_code == 404

    # 8. no duplicates on EPG re-import, plan refresh or restart
    n_jobs = _counts()["RecordingJob"]
    c.post("/api/v1/epg/import", files={"file": ("gids.xml", epg, "application/xml")})
    c.post("/api/v1/channels/npo1/plan/refresh")
    c.post("/api/v1/channels/npo1/plan/refresh")
    assert _counts()["RecordingJob"] == n_jobs
    c.__exit__(None, None, None)

    c2 = _client(make_settings(settings.data_dir))  # restart on the same volume
    assert c2.get("/api/v1/auto/status").json()["onboarding_done"] is True
    assert c2.get("/api/v1/auto/status").json()["desired_channels"] == ["npo1"]
    c2.post("/api/v1/auto/refresh")
    assert _counts()["RecordingJob"] == n_jobs
    assert c2.get(f"/api/v1/media/{job['media_id']}").status_code == 200

    # 9. retention: dry-run lists, real run deletes only expired recordings
    with session_scope() as db:
        mf = db.get(MediaFile, job["media_id"])
        mf.air_date = mf.air_date - timedelta(days=30)
    r = c2.post("/api/v1/retention/run", params={"dry_run": True}).json()
    assert job["media_id"] in [d["media_id"] for d in r["would_delete"]] and path.exists()
    r = c2.post("/api/v1/retention/run", params={"dry_run": False}).json()
    assert not path.exists()
    c2.post("/api/v1/live-source-providers/1/test")
    c2.__exit__(None, None, None)


def _media_path(mid: int) -> str:
    with session_scope() as db:
        return db.get(MediaFile, mid).path


def test_failover_mid_recording(settings, hls):
    c = _client(settings)
    m3u = _setup_sources(settings, hls)
    c.post("/api/v1/live-source-providers", json={"name": "lokaal", "type": "m3u_list", "config": {"path": str(m3u)}})
    r = c.post(
        "/api/v1/auto/start", json={"channels": ["NPO 1"], "plan_mode": "record_manual_only", "probe_seconds": 2}
    )
    assert r.status_code == 200, r.text
    r = c.post("/api/v1/channels/npo1/record", json={"minutes": 1})
    assert r.status_code == 201, r.text
    jid = r.json()["id"]
    wait_for(lambda: c.get(f"/api/v1/recordings/{jid}").json()["status"] == "recording", timeout=30)
    time.sleep(8)
    hls.stop("npo1-a")  # primary disappears mid-recording
    wait_for(lambda: len(c.get(f"/api/v1/recordings/{jid}").json()["sources_used"]) >= 2, timeout=60)
    c.post(f"/api/v1/recordings/{jid}/stop")
    job = wait_for(
        lambda: (j := c.get(f"/api/v1/recordings/{jid}").json())["status"] in {"ready", "failed"} and j, timeout=60
    )
    assert job["status"] == "ready", job
    assert job["completeness"] == "partial"  # stopped early + switch gap are recorded, not hidden
    assert job["segments"] >= 2
    primary = c.get("/api/v1/channels/npo1/sources").json()
    assert any(s["health_status"] in {"degraded", "down"} and "npo1-a" in s["url"] for s in primary)
    c.__exit__(None, None, None)


def test_pause_resume_and_cancel(settings, hls):
    c = _client(settings)
    m3u = _setup_sources(settings, hls)
    c.post("/api/v1/live-source-providers", json={"name": "lokaal", "type": "m3u_list", "config": {"path": str(m3u)}})
    c.post("/api/v1/auto/start", json={"channels": ["NPO 1"], "plan_mode": "record_manual_only", "probe_seconds": 2})
    start = now_utc() + timedelta(hours=2)
    r = c.post(
        "/api/v1/recordings",
        json={
            "channel_id": "npo1",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(minutes=30)).isoformat(),
            "title": "Later",
        },
    )
    assert r.status_code == 201
    dup = c.post(
        "/api/v1/recordings",
        json={
            "channel_id": "npo1",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(minutes=30)).isoformat(),
        },
    )
    assert dup.status_code == 409
    assert c.delete(f"/api/v1/recordings/{r.json()['id']}").status_code == 204
    assert c.get(f"/api/v1/recordings/{r.json()['id']}").json()["status"] == "cancelled"
    jid = c.post("/api/v1/channels/npo1/record", json={"minutes": 1}).json()["id"]
    wait_for(lambda: c.get(f"/api/v1/recordings/{jid}").json()["status"] == "recording", timeout=30)
    time.sleep(3)
    c.post(f"/api/v1/recordings/{jid}/pause")
    wait_for(lambda: c.get(f"/api/v1/recordings/{jid}").json()["status"] == "paused", timeout=15)
    c.post(f"/api/v1/recordings/{jid}/resume")
    wait_for(lambda: c.get(f"/api/v1/recordings/{jid}").json()["status"] == "recording", timeout=15)
    time.sleep(3)
    c.post(f"/api/v1/recordings/{jid}/stop")
    job = wait_for(
        lambda: (j := c.get(f"/api/v1/recordings/{jid}").json())["status"] in {"ready", "failed"} and j, timeout=60
    )
    assert job["status"] == "ready" and job["completeness"] == "partial" and job["gaps"]
    c.__exit__(None, None, None)


def test_security_basics(settings):
    c = _client(settings)
    viewer = c.post("/api/v1/tokens", json={"name": "jelly", "role": "viewer"}).json()["token"]
    v = TestClient(c.app)
    v.headers["Authorization"] = f"Bearer {viewer}"
    assert v.get("/api/v1/channels").status_code == 200
    assert (
        v.post("/api/v1/live-source-providers", json={"name": "x", "type": "m3u_list", "config": {}}).status_code == 403
    )
    assert v.get("/api/v1/channels", params={"token": viewer}).status_code == 200  # header wins; query not needed
    assert TestClient(c.app).get("/api/v1/channels", params={"token": viewer}).status_code == 401  # no query auth
    # secrets must be references, never literal values
    r = c.post(
        "/api/v1/live-source-providers",
        json={"name": "api", "type": "iptv_api", "config": {"url": "http://127.0.0.1:1/", "password": "plain"}},
    )
    assert r.status_code == 400
    # policy: no local files / link-local as stream source
    r = c.post("/api/v1/sources", json={"channel_id": "npo1", "type": "hls", "url": "http://169.254.169.254/x"})
    assert r.status_code == 400
    r = c.post("/api/v1/sources", json={"channel_id": "npo1", "type": "file", "url": "/etc/passwd"})
    assert r.status_code == 400
    # tokens in a user source URL never come back in API output
    r = c.post(
        "/api/v1/sources",
        json={"channel_id": "npo1", "type": "hls", "url": "http://127.0.0.1:9/live.m3u8?token=geheim123"},
    )
    assert r.status_code == 201, r.text
    assert "geheim123" not in r.text
    assert "geheim123" not in c.get("/api/v1/channels/npo1/sources").text
    assert "geheim123" not in c.get("/api/v1/sources").text
    assert (
        c.post(
            "/api/v1/channels/npo1/record", content=b"x" * (2 << 20), headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )
    err = c.get("/api/v1/channels/bestaat-niet").json()
    assert set(err) == {"code", "message", "details", "trace_id"}
    c.__exit__(None, None, None)
