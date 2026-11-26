"""Network and input boundaries for user-configured sources.

- Only explicit schemes; never file:/concat:/data: etc. from playlists (FFmpeg protocol injection).
- Link-local / metadata / unspecified addresses always blocked; private LAN allowed when configured (default on).
- Bounded downloads (size, time, redirects re-validated per hop).
"""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from .config import Settings

STREAM_SCHEMES = {"http", "https", "rtsp", "rtp", "udp"}
FETCH_SCHEMES = {"http", "https"}
# FFmpeg protocols for remote inputs. Deliberately no "file": an HLS playlist must not pull local files.
REMOTE_PROTOCOLS = "http,https,tcp,tls,crypto,rtp,udp,rtsp,httpproxy"


class PolicyError(ValueError):
    pass


def _check_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, settings: Settings, scheme: str) -> None:
    if ip.is_link_local or ip.is_unspecified or ip.is_reserved:
        raise PolicyError(f"address {ip} not allowed")
    if ip.is_multicast and scheme not in {"udp", "rtp"}:
        raise PolicyError(f"multicast address {ip} only for udp/rtp")
    if (ip.is_private or ip.is_loopback) and not settings.allow_private_networks:
        raise PolicyError(f"private address {ip} not allowed (allow_private_networks=false)")


def check_url(url: str, settings: Settings, schemes: set[str] = STREAM_SCHEMES, resolve: bool = True) -> str:
    if not isinstance(url, str) or len(url) > 4096 or any(c in url for c in "\r\n\t\x00 "):
        raise PolicyError("invalid url")
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in schemes:
        raise PolicyError(f"scheme '{scheme}' not allowed")
    host = parts.hostname
    if not host:
        raise PolicyError("url without host")
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        if not resolve:
            return url
        try:
            infos = socket.getaddrinfo(host, parts.port or 80, proto=socket.IPPROTO_TCP)
        except socket.gaierror as e:
            raise PolicyError(f"cannot resolve {host}") from e
        ips = [ipaddress.ip_address(str(i[4][0]).split("%")[0]) for i in infos]
    for ip in ips:
        _check_ip(ip, settings, scheme)
    return url


def check_local_path(path: str | Path, allowed_roots: list[Path]) -> Path:
    p = Path(path).resolve()
    if not any(p.is_relative_to(r.resolve()) for r in allowed_roots):
        raise PolicyError("path outside allowed directories")
    return p


def fetch_bytes(
    url: str,
    settings: Settings,
    max_bytes: int,
    headers: dict | None = None,
    max_redirects: int = 3,
    client: httpx.Client | None = None,
) -> bytes:
    """GET with size cap; every redirect target is re-checked against the policy."""
    own = client is None
    if client is None:
        client = httpx.Client(timeout=settings.http_timeout_seconds, follow_redirects=False)
    try:
        for _ in range(max_redirects + 1):
            check_url(url, settings, FETCH_SCHEMES)
            with client.stream("GET", url, headers=headers or {}) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                if int(r.headers.get("content-length") or 0) > max_bytes:
                    raise PolicyError("response too large")
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > max_bytes:
                        raise PolicyError("response too large")
                return bytes(buf)
        raise PolicyError("too many redirects")
    finally:
        if own:
            client.close()


def read_local_or_fetch(ref: str, settings: Settings, max_bytes: int) -> bytes:
    """Provider/EPG location: a path on the config volume or a user-given http(s) URL."""
    if urlsplit(ref).scheme in FETCH_SCHEMES:
        return fetch_bytes(ref, settings, max_bytes)
    p = check_local_path(
        ref if Path(ref).is_absolute() else settings.config_dir / ref, [settings.config_dir, settings.downloads_dir]
    )
    if p.stat().st_size > max_bytes:
        raise PolicyError("file too large")
    return p.read_bytes()
