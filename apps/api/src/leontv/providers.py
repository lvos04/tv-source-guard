"""Live source providers: turn a user-configured provider into candidate streams.

No provider endpoints ship with the app; every location comes from the user's provider configuration.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import yaml
from defusedxml import ElementTree as DET
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings
from .models import LiveSourceProvider
from .netpolicy import FETCH_SCHEMES, PolicyError, check_url, fetch_bytes, read_local_or_fetch

PROVIDER_TYPES = {
    "m3u_list",
    "iptv_api",
    "custom_http_search_api",
    "local_channel_registry",
    "enigma2_channel_list",
    "satip_scan",
    "dvb_scan",
    "local_tuner_registry",
    "capture_devices",
}
MAX_ENTRIES = 50_000
_ATTR = re.compile(r'([a-zA-Z0-9_-]+)="([^"]*)"')


def protocol_for(url: str) -> str:
    u = url.lower()
    scheme = urlsplit(u).scheme
    if scheme == "rtsp":
        return "satip"
    if scheme in {"udp", "rtp"}:
        return "http_ts"
    if ".m3u8" in u:
        return "hls"
    return "http_ts"


def parse_m3u(text: str, max_entries: int = MAX_ENTRIES) -> list[dict[str, Any]]:
    """Extended M3U (#EXTINF with tvg-id/tvg-name/group-title/tvg-logo). Unsafe URLs are dropped later by policy."""
    out: list[dict[str, Any]] = []
    meta: dict[str, Any] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            head, _, title = line.partition(",")
            attrs = dict(_ATTR.findall(head))
            meta = {
                "title": title.strip() or attrs.get("tvg-name", ""),
                "tvg_id": attrs.get("tvg-id") or None,
                "group": attrs.get("group-title") or None,
                "logo": attrs.get("tvg-logo") or None,
            }
        elif line.startswith("#"):
            continue
        else:
            m = meta or {"title": line.rsplit("/", 1)[-1], "tvg_id": None, "group": None, "logo": None}
            out.append({**m, "url": line, "protocol": protocol_for(line)})
            meta = None
            if len(out) >= max_entries:
                break
    return out


def _cfg(p: LiveSourceProvider, settings: Settings, key: str, default: Any = None) -> Any:
    v = (p.config or {}).get(key, default)
    return settings.secret(v) if isinstance(v, str) else v


def _host_url(p: LiveSourceProvider, settings: Settings, default_port: int, scheme: str = "http") -> str:
    host = str(_cfg(p, settings, "host", ""))
    if not re.fullmatch(r"[A-Za-z0-9.\-:\[\]]{1,255}", host):
        raise PolicyError("provider host missing or invalid")
    port = int(_cfg(p, settings, "port", default_port))
    return f"{scheme}://{host}:{port}"


def fetch_candidates(p: LiveSourceProvider, settings: Settings, query: str | None = None) -> list[dict[str, Any]]:
    """All candidates of a provider (query only used by search APIs). Raises on provider errors."""
    t = p.type
    mx = settings.max_playlist_bytes
    if t in {"m3u_list", "dvb_scan", "satip_scan", "local_tuner_registry"} and (
        _cfg(p, settings, "url") or _cfg(p, settings, "path") or _cfg(p, settings, "m3u_url")
    ):
        ref = _cfg(p, settings, "url") or _cfg(p, settings, "path") or _cfg(p, settings, "m3u_url")
        return parse_m3u(read_local_or_fetch(str(ref), settings, mx).decode("utf-8", errors="replace"))
    if t in {"local_tuner_registry", "dvb_scan"} and _cfg(p, settings, "lineup_url"):
        # HDHomeRun-compatible lineup.json: [{GuideNumber, GuideName, URL}]
        data = json.loads(fetch_bytes(str(_cfg(p, settings, "lineup_url")), settings, mx))
        return [
            {
                "title": d.get("GuideName", ""),
                "tvg_id": None,
                "group": None,
                "logo": None,
                "url": d.get("URL", ""),
                "protocol": "http_ts",
            }
            for d in data[:MAX_ENTRIES]
            if d.get("URL")
        ]
    if t == "satip_scan":
        base = _host_url(p, settings, 554, "rtsp")
        out = []
        for ch in _cfg(p, settings, "channels", []) or []:
            tune = str(ch.get("tune", ""))
            if not re.fullmatch(r"[A-Za-z0-9=&.,_-]{1,500}", tune):
                continue
            out.append(
                {
                    "title": ch.get("name", ""),
                    "tvg_id": ch.get("epg_id"),
                    "group": None,
                    "logo": None,
                    "url": f"{base}/?{tune}",
                    "protocol": "satip",
                }
            )
        return out
    if t == "enigma2_channel_list":
        return _enigma2(p, settings)
    if t in {"iptv_api", "custom_http_search_api"}:
        url = str(_cfg(p, settings, "url", ""))
        if urlsplit(url).scheme not in FETCH_SCHEMES:
            raise PolicyError("search api url must be http(s)")
        sep = "&" if "?" in url else "?"
        headers = {}
        if _cfg(p, settings, "api_key"):
            headers[str(_cfg(p, settings, "api_key_header", "X-Api-Key"))] = str(_cfg(p, settings, "api_key"))
        data = json.loads(
            fetch_bytes(f"{url}{sep}{urlencode({'q': query or '', 'country': 'NL'})}", settings, mx, headers=headers)
        )
        rows = data.get("results", data) if isinstance(data, dict) else data
        return [
            {
                "title": r.get("title", ""),
                "tvg_id": r.get("tvg_id") or r.get("epg_id"),
                "group": r.get("group"),
                "logo": None,
                "url": r.get("url", ""),
                "protocol": r.get("protocol") or protocol_for(r.get("url", "")),
                "hints": {k: r[k] for k in ("resolution", "codec") if k in r},
            }
            for r in rows[:MAX_ENTRIES]
            if isinstance(r, dict) and r.get("url")
        ]
    if t == "local_channel_registry":
        return [
            {
                "title": c.get("name", ""),
                "tvg_id": c.get("channel_id") or c.get("epg_id"),
                "group": None,
                "logo": None,
                "url": c.get("url", ""),
                "protocol": c.get("type") or protocol_for(c.get("url", "")),
            }
            for c in _cfg(p, settings, "channels", []) or []
            if c.get("url")
        ]
    if t == "capture_devices":
        return [
            {
                "title": d.get("name", ""),
                "tvg_id": d.get("channel_id"),
                "group": None,
                "logo": None,
                "url": d.get("device", ""),
                "protocol": "capture",
                "config": {"audio_device": d.get("audio_device")},
            }
            for d in _cfg(p, settings, "devices", []) or []
        ]
    raise PolicyError(f"unsupported provider type/config: {t}")


def _enigma2(p: LiveSourceProvider, settings: Settings) -> list[dict[str, Any]]:
    base = _host_url(p, settings, 80)
    stream_port = int(_cfg(p, settings, "stream_port", 8001))
    host = urlsplit(base).hostname
    bouquets = [_cfg(p, settings, "bouquet")] if _cfg(p, settings, "bouquet") else None
    if bouquets is None:
        root = DET.fromstring(fetch_bytes(f"{base}/web/getservices", settings, settings.max_playlist_bytes))
        bouquets = [e.findtext("e2servicereference") for e in root.iter("e2service")][:20]
    out = []
    for b in bouquets:
        root = DET.fromstring(
            fetch_bytes(f"{base}/web/getservices?sRef={quote(str(b))}", settings, settings.max_playlist_bytes)
        )
        for e in root.iter("e2service"):
            ref, name = e.findtext("e2servicereference") or "", e.findtext("e2servicename") or ""
            if ref.startswith("1:64:") or not ref:  # markers
                continue
            out.append(
                {
                    "title": name,
                    "tvg_id": None,
                    "group": None,
                    "logo": None,
                    "url": f"http://{host}:{stream_port}/{quote(ref, safe=':')}",
                    "protocol": "enigma2",
                }
            )
    return out


# ---- provider config file (/config/live-source-providers.yaml) ----------------------------------------------
def validate_provider(name: str, ptype: str, config: dict[str, Any], settings: Settings) -> None:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", name or ""):
        raise PolicyError("provider name: letters, digits, _ . -")
    if ptype not in PROVIDER_TYPES:
        raise PolicyError(f"provider type must be one of {sorted(PROVIDER_TYPES)}")
    for key in ("url", "m3u_url", "lineup_url"):
        v = config.get(key)
        if isinstance(v, str) and urlsplit(v).scheme:
            check_url(v, settings, FETCH_SCHEMES, resolve=False)
    for k, v in config.items():
        if any(s in k for s in ("password", "api_key", "token", "secret")) and v and not str(v).startswith("${"):
            raise PolicyError(f"'{k}' must be a secret reference like ${{NAME}} (store values in secrets.yaml)")


def sync_provider_file(db: Session, settings: Settings, path: Path | None = None) -> int:
    """Upsert providers from the user's YAML; providers removed from the file are disabled."""
    path = path or settings.config_dir / "live-source-providers.yaml"
    if not path.exists():
        return 0
    data = yaml.safe_load(path.read_text()) or {}
    seen = set()
    for entry in data.get("live_source_providers", []) or []:
        entry = dict(entry)
        name, ptype = str(entry.pop("name", "")), str(entry.pop("type", ""))
        trust = float(entry.pop("trust", 0.8))
        enabled = bool(entry.pop("enabled", True))
        validate_provider(name, ptype, entry, settings)
        p = db.scalar(select(LiveSourceProvider).where(LiveSourceProvider.name == name))
        if p is None:
            p = LiveSourceProvider(name=name, type=ptype)
            db.add(p)
        p.type, p.config, p.trust, p.enabled, p.from_file = ptype, entry, min(max(trust, 0.0), 1.0), enabled, True
        seen.add(name)
    for p in db.scalars(select(LiveSourceProvider).where(LiveSourceProvider.from_file.is_(True))):
        if p.name not in seen:
            p.enabled = False
    db.flush()
    return len(seen)
