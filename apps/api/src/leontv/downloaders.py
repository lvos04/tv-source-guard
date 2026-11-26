"""Download clients for SABnzbd and qBittorrent, plus infohash helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_TORRENT_BYTES = 10 * 1024 * 1024

_HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
_BASE32 = re.compile(r"^[A-Za-z2-7]{32}$")

_QUEUED_STATES = {"queued", "paused"}
_QBIT_COMPLETED_STATES = {
    "uploading",
    "stalledup",
    "pausedup",
    "stoppedup",
    "queuedup",
    "checkingup",
    "forcedup",
}
_QBIT_FAILED_STATES = {"error", "missingfiles"}


@dataclass
class DownloadStatus:
    state: str  # queued|downloading|completed|failed|unknown
    progress: float  # 0.0..1.0
    path: str | None = None  # map met resultaat (bij completed)
    error: str | None = None


class DownloadError(Exception):
    """Raised for download-client failures; never contains credentials."""


def _validate_base_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("base_url must be an http(s) URL")
    return base_url.rstrip("/")


def _clamp_ratio(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number))


def _percent(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, number / 100.0))


class _ClientBase:
    def __init__(self, base_url: str, client: httpx.Client | None, timeout: float) -> None:
        self._base = _validate_base_url(base_url)
        if client is None:
            client = httpx.Client(timeout=timeout, follow_redirects=False)
        self._client = client

    def _request(self, method: str, path: str, **kwargs: Any) -> tuple[int, bytes]:
        try:
            with self._client.stream(method, self._base + path, **kwargs) as response:
                body = bytearray()
                for chunk in response.iter_bytes(65536):
                    body += chunk
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise DownloadError("response too large")
                status_code = response.status_code
        except DownloadError:
            raise
        except httpx.HTTPError as exc:
            raise DownloadError(f"request failed: {type(exc).__name__}") from exc
        return status_code, bytes(body)


class SabnzbdClient(_ClientBase):
    def __init__(
        self,
        base_url: str,
        api_key: str,
        category: str = "leontv",
        client: httpx.Client | None = None,
        timeout: float = 15.0,
    ) -> None:
        super().__init__(base_url, client, timeout)
        self._api_key = api_key
        self._category = category

    def add_nzb(self, filename: str, data: bytes) -> str:
        status_code, body = self._request(
            "POST",
            "/api",
            data={
                "mode": "addfile",
                "apikey": self._api_key,
                "cat": self._category,
                "output": "json",
            },
            files={"name": (filename, data, "application/octet-stream")},
        )
        payload = self._json(status_code, body)
        if payload.get("status") is not True:
            raise DownloadError("SABnzbd rejected the file")
        nzo_ids = payload.get("nzo_ids") or []
        if not nzo_ids or not isinstance(nzo_ids[0], str):
            raise DownloadError("SABnzbd returned no nzo_id")
        return nzo_ids[0]

    def status(self, nzo_id: str) -> DownloadStatus:
        status_code, body = self._request(
            "GET",
            "/api",
            params={
                "mode": "queue",
                "output": "json",
                "apikey": self._api_key,
                "nzo_ids": nzo_id,
            },
        )
        queue = self._json(status_code, body).get("queue", {})
        for slot in queue.get("slots", []):
            if isinstance(slot, dict) and slot.get("nzo_id") == nzo_id:
                name = str(slot.get("status", "")).lower()
                state = "queued" if name in _QUEUED_STATES else "downloading"
                return DownloadStatus(state=state, progress=_percent(slot.get("percentage"), 0.0))
        status_code, body = self._request(
            "GET",
            "/api",
            params={
                "mode": "history",
                "output": "json",
                "apikey": self._api_key,
                "nzo_ids": nzo_id,
            },
        )
        history = self._json(status_code, body).get("history", {})
        for slot in history.get("slots", []):
            if isinstance(slot, dict) and slot.get("nzo_id") == nzo_id:
                name = str(slot.get("status", "")).lower()
                if name == "completed":
                    return DownloadStatus("completed", 1.0, path=slot.get("storage"))
                if name == "failed":
                    return DownloadStatus(
                        "failed",
                        _percent(slot.get("percentage", 0), 0.0),
                        error=slot.get("fail_message"),
                    )
        return DownloadStatus("unknown", 0.0)

    @staticmethod
    def _json(status_code: int, body: bytes) -> dict:
        if status_code != 200:
            raise DownloadError(f"SABnzbd request failed (HTTP {status_code})")
        try:
            payload = json.loads(body)
        except ValueError:
            raise DownloadError("SABnzbd returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise DownloadError("SABnzbd returned invalid JSON")
        return payload


class QbittorrentClient(_ClientBase):
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        category: str = "leontv",
        save_path: str | None = None,
        client: httpx.Client | None = None,
        timeout: float = 15.0,
    ) -> None:
        super().__init__(base_url, client, timeout)
        self._username = username
        self._password = password
        self._category = category
        self._save_path = save_path
        self._authenticated = False

    def add_torrent(self, filename: str, data: bytes) -> str:
        infohash = torrent_infohash(data)
        self._post_torrent(
            data=self._form(),
            files={"torrents": (filename, data, "application/x-bittorrent")},
        )
        return infohash

    def add_magnet(self, uri: str) -> str:
        infohash = magnet_infohash(uri)
        self._post_torrent(data={**self._form(), "urls": uri})
        return infohash

    def _post_torrent(self, **kwargs: Any) -> None:
        status_code, body = self._authenticated_request(
            "POST", "/api/v2/torrents/add", **kwargs
        )
        if status_code != 200 or body.strip() != b"Ok.":
            raise DownloadError("qBittorrent rejected the torrent")

    def status(self, infohash: str) -> DownloadStatus:
        status_code, body = self._authenticated_request(
            "GET",
            "/api/v2/torrents/info",
            params={"hashes": infohash.lower()},
        )
        if status_code != 200:
            raise DownloadError(f"qBittorrent request failed (HTTP {status_code})")
        try:
            items = json.loads(body)
        except ValueError:
            raise DownloadError("qBittorrent returned invalid JSON") from None
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            return DownloadStatus("unknown", 0.0)
        item = items[0]
        state = str(item.get("state", "")).lower()
        progress = _clamp_ratio(item.get("progress"))
        if state in _QBIT_COMPLETED_STATES:
            return DownloadStatus("completed", progress, path=item.get("content_path"))
        if state in _QBIT_FAILED_STATES:
            return DownloadStatus("failed", progress, error=f"torrent state: {state}")
        if state == "queueddl":
            return DownloadStatus("queued", progress)
        return DownloadStatus("downloading", progress)

    def _form(self) -> dict:
        form = {"category": self._category}
        if self._save_path is not None:
            form["savepath"] = self._save_path
        return form

    def _login(self) -> None:
        status_code, body = self._request(
            "POST",
            "/api/v2/auth/login",
            data={"username": self._username, "password": self._password},
        )
        if status_code != 200 or body.strip() != b"Ok.":
            raise DownloadError("qBittorrent login failed")
        self._authenticated = True

    def _authenticated_request(
        self, method: str, path: str, **kwargs: Any
    ) -> tuple[int, bytes]:
        if not self._authenticated:
            self._login()
        status_code, body = self._request(method, path, **kwargs)
        if status_code == 403:
            self._authenticated = False
            self._login()
            status_code, body = self._request(method, path, **kwargs)
        if status_code == 403:
            raise DownloadError("qBittorrent request rejected (HTTP 403)")
        return status_code, body


def torrent_infohash(data: bytes) -> str:
    if len(data) > MAX_TORRENT_BYTES:
        raise ValueError("torrent data too large")
    try:
        value, pos = _bdecode(data, 0)
    except ValueError:
        raise
    if pos != len(data):
        raise ValueError("trailing data after bencoded value")
    if not isinstance(value, dict) or not isinstance(value.get("info"), dict):
        raise ValueError("not a valid torrent file")
    return hashlib.sha1(_bencode(value["info"])).hexdigest()


def magnet_infohash(uri: str) -> str:
    if not isinstance(uri, str) or not uri.startswith("magnet:?"):
        raise ValueError("not a magnet URI")
    params = parse_qs(uri[len("magnet:?") :])
    for raw in params.get("xt", []):
        if raw.lower().startswith("urn:btih:"):
            return _infohash_from_btih(raw[len("urn:btih:") :])
    raise ValueError("magnet URI has no btih info hash")


def _infohash_from_btih(value: str) -> str:
    value = value.strip()
    if _HEX40.fullmatch(value):
        return value.lower()
    if _BASE32.fullmatch(value):
        try:
            decoded = base64.b32decode(value.upper() + "=" * (-len(value) % 8))
        except ValueError:
            raise ValueError("invalid base32 info hash") from None
        return decoded.hex()
    raise ValueError("unknown info hash format")


def _bdecode(data: bytes, pos: int) -> tuple[Any, int]:
    if pos >= len(data):
        raise ValueError("unexpected end of bencoded data")
    token = data[pos : pos + 1]
    if token == b"i":
        end = data.find(b"e", pos + 1)
        if end == -1:
            raise ValueError("unterminated integer")
        text = data[pos + 1 : end]
        digits = text[1:] if text.startswith(b"-") else text
        if not digits.isdigit():
            raise ValueError("invalid bencode integer")
        return int(text), end + 1
    if token == b"l":
        items: list = []
        pos += 1
        while True:
            item, pos = _bdecode(data, pos)
            items.append(item)
            if data[pos : pos + 1] == b"e":
                return items, pos + 1
    if token == b"d":
        mapping: dict = {}
        previous_key = b""
        pos += 1
        while True:
            if data[pos : pos + 1] == b"e":
                return mapping, pos + 1
            key, pos = _bdecode(data, pos)
            if not isinstance(key, (bytes, bytearray)):
                raise ValueError("bencode dict keys must be strings")
            key = bytes(key)
            if key <= previous_key:
                raise ValueError("bencode dict keys out of order")
            previous_key = key
            value, pos = _bdecode(data, pos)
            mapping[key] = value
    if token.isdigit():
        colon = data.find(b":", pos)
        if colon == -1:
            raise ValueError("unterminated string length")
        length_text = data[pos:colon]
        if not length_text.isdigit():
            raise ValueError("invalid bencode string length")
        start = colon + 1
        end = start + int(length_text)
        if end > len(data):
            raise ValueError("string length exceeds data")
        return data[start:end], end
    raise ValueError("invalid bencode token")


def _bencode(value: Any) -> bytes:
    if isinstance(value, bool):
        raise ValueError("unsupported bencode value")
    if isinstance(value, int):
        return b"i" + str(value).encode("ascii") + b"e"
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        return str(len(raw)).encode("ascii") + b":" + raw
    if isinstance(value, (list, tuple)):
        return b"l" + b"".join(_bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        parts = [b"d"]
        for key in sorted(value):
            parts.append(_bencode(key))
            parts.append(_bencode(value[key]))
        parts.append(b"e")
        return b"".join(parts)
    raise ValueError("unsupported bencode value")
