"""Unit tests: resolver, scoring, planner (dedupe, DST), retention, netpolicy, redaction, signatures."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from leontv import planner
from leontv.channels import load_seed, resolve_one, resolve_text
from leontv.config import Settings
from leontv.discovery import WEIGHTS, channel_match, score_candidate
from leontv.models import Channel
from leontv.netpolicy import PolicyError, check_local_path, check_url
from leontv.probe import input_args
from leontv.retention import expired
from leontv.security import redact, sign, verify_signature


@pytest.fixture(scope="module")
def chans() -> list[Channel]:
    return [Channel(**{**c, "is_active": True}) for c in load_seed()]


# ---- resolver --------------------------------------------------------------------------------------------
def test_resolve_exact_and_alias(chans):
    assert resolve_one("NPO 1", chans) == ("resolved", [{"id": "npo1", "name": "NPO 1", "score": 1.0}])
    assert resolve_one("npo1", chans)[1][0]["id"] == "npo1"
    assert resolve_one("rtl4", chans)[1][0]["id"] == "rtl4"


def test_resolve_ambiguous_prefix(chans):
    st, opts = resolve_one("NPO", chans)
    assert st == "ambiguous"
    assert {"npo1", "npo2", "npo3"} <= {o["id"] for o in opts}


def test_resolve_unknown(chans):
    assert resolve_one("Zender Die Niet Bestaat XYZ", chans)[0] == "unknown"


def test_resolve_text_groups_and_intents(chans):
    r = resolve_text("NPO 1, RTL 4 en alle nieuwszenders. Neem alles op en zet het in Jellyfin", chans)
    ids = {x["channel_id"] for x in r.resolved}
    assert {"npo1", "rtl4", "nponieuws"} <= ids
    assert r.intents == {"plan_mode": "record_all", "publish_to_jellyfin": True}
    assert not r.unknown
    r = resolve_text("Zet NPO 1, RTL 4, NPO 2 en alle nieuwszenders erin en neem alles op", chans)
    assert {"npo1", "npo2", "rtl4"} <= {x["channel_id"] for x in r.resolved} and not r.unknown


def test_at5_aliases_are_not_other_broadcasters(chans):
    at5 = next(c for c in chans if c.id == "at5")
    assert "avrotros" not in at5.aliases and "amsterdam" not in at5.aliases


def test_seed_ids_unique_and_no_urls():
    seed = load_seed()
    assert len({c["id"] for c in seed}) == len(seed)
    assert "://" not in str(seed)  # registry ships no source endpoints


# ---- scoring ------------------------------------------------------------------------------------------------
def test_weights_sum_to_one():
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_score_explainable_and_ordered():
    good = {
        "ok": True,
        "video": True,
        "height": 1080,
        "stable": True,
        "latency_ms": 800,
        "video_codec": "h264",
        "audio_codec": "aac",
    }
    weak = {**good, "height": 360, "stable": False, "read_s": 1, "sample_s": 4, "latency_ms": 6000}
    s1, d1 = score_candidate(0.95, good, 0.8, None)
    s2, _ = score_candidate(0.95, weak, 0.8, None)
    assert s1 > s2 > 0
    assert set(d1["components"]) == set(WEIGHTS)
    assert score_candidate(1.0, {"ok": False, "error": "timeout"}, 1.0, 1.0)[0] == 0.0
    assert score_candidate(0.95, weak, 0.8, None, pinned=True)[0] > s2


def test_channel_match(chans):
    npo1 = next(c for c in chans if c.id == "npo1")
    assert channel_match({"title": "NPO 1 HD"}, npo1)[0] >= 0.9
    assert channel_match({"title": "BE: NPO 1"}, npo1)[0] == 0.0
    assert channel_match({"title": "RTL 4"}, npo1)[0] == 0.0


# ---- planner -------------------------------------------------------------------------------------------------
def _plan(**kw):
    base = {
        "channel_id": "npo1",
        "mode": "record_time_windows",
        "enabled": True,
        "id": 1,
        "windows": [],
        "categories": [],
        "quality_profile": "original",
    }
    return SimpleNamespace(**{**base, **kw})


def test_window_ranges_dst_spring_forward():
    tz = ZoneInfo("Europe/Amsterdam")
    plan = _plan(windows=[{"days": ["sun"], "start": "01:00", "end": "04:00"}])
    lo = datetime(2026, 3, 28, 12, tzinfo=UTC)
    rng = planner._window_ranges(plan, tz, lo, lo + timedelta(days=2))
    assert len(rng) == 1
    s, e = rng[0]
    assert e - s == timedelta(hours=2)  # 01:00-04:00 local on the night clocks jump forward is 2 real hours
    assert s == datetime(2026, 3, 29, 0, tzinfo=UTC)


def test_window_ranges_dst_fall_back_and_midnight():
    tz = ZoneInfo("Europe/Amsterdam")
    plan = _plan(windows=[{"days": ["sat"], "start": "23:00", "end": "04:00"}])
    lo = datetime(2026, 10, 24, 12, tzinfo=UTC)
    ((s, e),) = planner._window_ranges(plan, tz, lo, lo + timedelta(days=2))
    assert e - s == timedelta(hours=6)  # crosses midnight and the extra hour


def test_validate_plan_rejects_bad_input():
    with pytest.raises(ValueError):
        planner.validate_plan({"mode": "steal_everything"})
    with pytest.raises(ValueError):
        planner.validate_plan({"windows": [{"days": ["mon"], "start": "25:00", "end": "26:00"}]})
    planner.validate_plan({"mode": "record_all", "windows": []})


# ---- retention --------------------------------------------------------------------------------------------
def test_retention_rules():
    now = datetime(2026, 11, 26, 12, tzinfo=UTC)
    plan = SimpleNamespace(mode="record_all", retention_days=7, keep_watched_days=30, catchup_minutes=60)
    old = SimpleNamespace(
        keep=False, origin="recording", air_date=now - timedelta(days=8), created_at=now, watched_at=None, duration_ms=0
    )
    assert expired(old, plan, now)
    assert expired(SimpleNamespace(**{**vars(old), "keep": True}), plan, now) is None
    assert expired(SimpleNamespace(**{**vars(old), "origin": "import"}), plan, now) is None
    assert expired(SimpleNamespace(**{**vars(old), "watched_at": now}), plan, now) is None  # watched: 30 days
    cur = SimpleNamespace(mode="record_current", retention_days=7, keep_watched_days=0, catchup_minutes=60)
    assert expired(SimpleNamespace(**{**vars(old), "air_date": now - timedelta(hours=2)}), cur, now)
    assert expired(SimpleNamespace(**{**vars(old), "air_date": now - timedelta(minutes=30)}), cur, now) is None


# ---- network / input policy --------------------------------------------------------------------------------
def test_netpolicy(tmp_path):
    s = Settings(data_dir=tmp_path)
    assert check_url("http://127.0.0.1:8080/x.m3u8", s)
    for bad in [
        "file:///etc/passwd",
        "http://169.254.169.254/latest",
        "http://0.0.0.0/",
        "gopher://x",
        "http://a b/",
        "http://x/\r\nHost: y",
    ]:
        with pytest.raises(PolicyError):
            check_url(bad, s, resolve=False)
    s.allow_private_networks = False
    with pytest.raises(PolicyError):
        check_url("http://192.168.1.10/x", s)
    root = tmp_path / "dl"
    root.mkdir()
    with pytest.raises(PolicyError):
        check_local_path(root / ".." / "etc", [root])


def test_ffmpeg_input_args_are_restricted(tmp_path):
    s = Settings(data_dir=tmp_path)
    s.ensure_dirs()
    args = input_args("hls", "http://127.0.0.1:1/a.m3u8", s, {})
    assert "-protocol_whitelist" in args and "file" not in args[args.index("-protocol_whitelist") + 1].split(",")
    with pytest.raises(PolicyError):
        input_args("file", "/etc/passwd", s, {})
    with pytest.raises(PolicyError):
        input_args("hls", "concat:http://a|http://b", s, {})


def test_redaction_and_signatures():
    txt = "GET http://user:geheim@host/x?token=abc&api_key=def&q=1 sk=SECRETVALUE"
    out = redact(txt, ["SECRETVALUE"])
    assert "geheim" not in out and "abc" not in out and "def" not in out and "SECRETVALUE" not in out
    assert "q=1" in out
    sig = sign("k", "media:1", ttl_s=60, now=1000)
    assert verify_signature("k", "media:1", sig, now=1010)
    assert not verify_signature("k", "media:2", sig, now=1010)
    assert not verify_signature("k", "media:1", sig, now=2000)
    assert not verify_signature("other", "media:1", sig, now=1010)
