"""Tests for leontv.downloaders, using httpx.MockTransport (no network)."""

import base64
import hashlib

import httpx
import pytest

from leontv.downloaders import (
    DownloadError,
    DownloadStatus,
    QbittorrentClient,
    SabnzbdClient,
    magnet_infohash,
    torrent_infohash,
)

SABNZBD_URL = "http://127.0.0.1:8080"
QBIT_URL = "http://127.0.0.1:8081"

INFO_DICT = b"d6:lengthi100e4:name1:xe"
TORRENT = b"d8:announce22:http://example.com/ann4:info" + INFO_DICT + b"e"
INFO2 = b"d4:name3:big10:piece_leni32768e6:pieces20:" + b"\x0a" * 20 + b"e"
TORRENT2 = b"d8:announce1:x4:info" + INFO2 + b"e"
INFOHASH = hashlib.sha1(INFO_DICT).hexdigest()


def make_sabnzbd(queue_slots=(), history_slots=(), **kwargs):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"status": True, "nzo_ids": ["SABnzbd_nzo_1"]})
        if request.url.params.get("mode") == "queue":
            return httpx.Response(200, json={"queue": {"slots": list(queue_slots)}})
        return httpx.Response(200, json={"history": {"slots": list(history_slots)}})

    client = SabnzbdClient(
        SABNZBD_URL, "sab-key", client=httpx.Client(transport=httpx.MockTransport(handler)), **kwargs
    )
    return client, calls


def make_qbit(transport, save_path=None):
    return QbittorrentClient(
        QBIT_URL, "user", "secret-pass", save_path=save_path,
        client=httpx.Client(transport=transport),
    )


def make_qbit_transport(status_items=None, add_responses=((200, "Ok."),), login_response="Ok."):
    logins = []
    add_calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/auth/login":
            logins.append(request)
            return httpx.Response(200, text=login_response)
        if request.url.path == "/api/v2/torrents/add":
            add_calls.append(request)
            code, text = add_responses[min(len(add_calls) - 1, len(add_responses) - 1)]
            return httpx.Response(code, text=text)
        if request.url.path == "/api/v2/torrents/info":
            return httpx.Response(200, json=list(status_items or []))
        return httpx.Response(404, text="not found")

    return httpx.MockTransport(handler), logins, add_calls


def torrent_item(state, progress=0.0, content_path=""):
    return {
        "hash": INFOHASH,
        "state": state,
        "progress": progress,
        "content_path": content_path,
        "save_path": "/data/downloads",
    }


def test_download_status_defaults():
    status = DownloadStatus("queued", 0.0)
    assert status.path is None
    assert status.error is None


def test_add_nzb_returns_nzo_id():
    client, calls = make_sabnzbd()
    assert client.add_nzb("show.nzb", b"<nzb/>") == "SABnzbd_nzo_1"
    (request,) = calls
    assert request.method == "POST"
    assert request.url.path == "/api"
    body = request.read()
    assert b'name="name"' in body
    assert b'filename="show.nzb"' in body
    assert b"<nzb/>" in body
    assert b'name="mode"' in body
    assert b"addfile" in body
    assert b'name="apikey"' in body
    assert b"sab-key" in body
    assert b'name="cat"' in body
    assert b"leontv" in body
    assert b'name="output"' in body
    assert b"json" in body


def test_add_nzb_custom_category():
    client, calls = make_sabnzbd(category="tv")
    client.add_nzb("show.nzb", b"<nzb/>")
    body = calls[0].read()
    assert b'name="cat"' in body
    assert b"\r\ntv\r\n" in body


def test_add_nzb_rejects_failure():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"status": False, "error": "bad"})
    )
    client = SabnzbdClient(SABNZBD_URL, "k", client=httpx.Client(transport=transport))
    with pytest.raises(DownloadError):
        client.add_nzb("a.nzb", b"x")


def test_status_queue_downloading():
    slots = [{"nzo_id": "SABnzbd_nzo_1", "status": "Downloading", "percentage": 42}]
    client, calls = make_sabnzbd(queue_slots=slots)
    status = client.status("SABnzbd_nzo_1")
    assert status.state == "downloading"
    assert status.progress == pytest.approx(0.42)
    assert len(calls) == 1
    assert calls[0].url.params["mode"] == "queue"
    assert calls[0].url.params["apikey"] == "sab-key"


def test_status_queue_queued():
    slots = [{"nzo_id": "SABnzbd_nzo_1", "status": "Queued", "percentage": 0}]
    client, calls = make_sabnzbd(queue_slots=slots)
    status = client.status("SABnzbd_nzo_1")
    assert status.state == "queued"
    assert status.progress == 0.0


def test_status_history_completed():
    slots = [{"nzo_id": "SABnzbd_nzo_1", "status": "Completed", "storage": "/data/finished/ep"}]
    client, calls = make_sabnzbd(history_slots=slots)
    status = client.status("SABnzbd_nzo_1")
    assert status.state == "completed"
    assert status.progress == 1.0
    assert status.path == "/data/finished/ep"
    assert [call.url.params["mode"] for call in calls] == ["queue", "history"]


def test_status_history_failed():
    slots = [
        {
            "nzo_id": "SABnzbd_nzo_1",
            "status": "Failed",
            "storage": "",
            "fail_message": "not enough data",
        }
    ]
    client, _ = make_sabnzbd(history_slots=slots)
    status = client.status("SABnzbd_nzo_1")
    assert status.state == "failed"
    assert status.error == "not enough data"


def test_status_unknown_when_missing():
    client, calls = make_sabnzbd()
    status = client.status("SABnzbd_nzo_missing")
    assert status.state == "unknown"
    assert status.progress == 0.0
    assert len(calls) == 2


def test_qbit_add_torrent():
    transport, logins, add_calls = make_qbit_transport()
    client = make_qbit(transport)
    assert client.add_torrent("show.torrent", TORRENT) == INFOHASH
    assert len(logins) == 1
    login_body = logins[0].read()
    assert b"username=user" in login_body
    assert b"password=secret-pass" in login_body
    add_body = add_calls[0].read()
    assert b'name="torrents"' in add_body
    assert b'name="category"' in add_body
    assert b"leontv" in add_body
    assert b'name="savepath"' not in add_body


def test_qbit_add_torrent_save_path():
    transport, _logins, add_calls = make_qbit_transport()
    client = make_qbit(transport, save_path="/data/downloads")
    assert client.add_torrent("show.torrent", TORRENT) == INFOHASH
    body = add_calls[0].read()
    assert b'name="savepath"' in body
    assert b"/data/downloads" in body


def test_qbit_add_magnet():
    transport, _logins, add_calls = make_qbit_transport()
    client = make_qbit(transport)
    uri = "magnet:?xt=urn:btih:" + INFOHASH.upper()
    assert client.add_magnet(uri) == INFOHASH
    assert b"urls=magnet%3A" in add_calls[0].read()


def test_qbit_add_403_relogs_once():
    transport, logins, add_calls = make_qbit_transport(
        add_responses=[(403, ""), (200, "Ok.")]
    )
    client = make_qbit(transport)
    assert client.add_torrent("show.torrent", TORRENT) == INFOHASH
    assert len(logins) == 2
    assert len(add_calls) == 2


def test_qbit_login_failure_raises_without_leaking_password():
    transport, _logins, _add_calls = make_qbit_transport(login_response="Fails.")
    client = make_qbit(transport)
    with pytest.raises(DownloadError) as excinfo:
        client.add_torrent("show.torrent", TORRENT)
    assert "secret-pass" not in str(excinfo.value)


@pytest.mark.parametrize(
    "state",
    ["uploading", "stalledUP", "pausedUP", "stoppedUP", "queuedUP", "checkingUP", "forcedUP"],
)
def test_qbit_status_completed(state):
    transport, _logins, _add_calls = make_qbit_transport(
        status_items=[torrent_item(state, 1.0, "/data/ep.mkv")]
    )
    status = make_qbit(transport).status(INFOHASH.upper())
    assert status.state == "completed"
    assert status.path == "/data/ep.mkv"
    assert status.progress == 1.0


@pytest.mark.parametrize("state", ["error", "missingFiles"])
def test_qbit_status_failed(state):
    transport, _logins, _add_calls = make_qbit_transport(status_items=[torrent_item(state)])
    status = make_qbit(transport).status(INFOHASH)
    assert status.state == "failed"
    assert status.error is not None


def test_qbit_status_downloading():
    transport, _logins, _add_calls = make_qbit_transport(
        status_items=[torrent_item("downloading", 0.25)]
    )
    status = make_qbit(transport).status(INFOHASH)
    assert status.state == "downloading"
    assert status.progress == pytest.approx(0.25)


def test_qbit_status_queued():
    transport, _logins, _add_calls = make_qbit_transport(status_items=[torrent_item("queuedDL")])
    status = make_qbit(transport).status(INFOHASH)
    assert status.state == "queued"


def test_qbit_status_unknown_when_not_found():
    transport, _logins, _add_calls = make_qbit_transport(status_items=[])
    status = make_qbit(transport).status(INFOHASH)
    assert status.state == "unknown"
    assert status.progress == 0.0


def test_magnet_infohash_hex():
    assert magnet_infohash("magnet:?xt=urn:btih:" + INFOHASH.upper()) == INFOHASH


def test_magnet_infohash_base32():
    digest = b"\x11" * 20
    encoded = base64.b32encode(digest).decode().rstrip("=")
    assert len(encoded) == 32
    assert magnet_infohash("magnet:?xt=urn:btih:" + encoded) == digest.hex()
    assert magnet_infohash("magnet:?xt=urn:btih:" + encoded.lower()) == digest.hex()


@pytest.mark.parametrize(
    "uri",
    [
        "http://example.com/xt",
        "magnet:xt=urn:btih:abc",
        "magnet:?dn=only",
        "magnet:?xt=urn:btih:short",
        "magnet:?xt=urn:btih:zzzz",
        "",
    ],
)
def test_magnet_infohash_rejects(uri):
    with pytest.raises(ValueError):
        magnet_infohash(uri)


def test_torrent_infohash_simple():
    assert torrent_infohash(TORRENT) == INFOHASH


def test_torrent_infohash_hashes_only_info_dict():
    assert torrent_infohash(TORRENT2) == hashlib.sha1(INFO2).hexdigest()


def test_torrent_infohash_too_large():
    with pytest.raises(ValueError):
        torrent_infohash(b"i" * (10 * 1024 * 1024 + 1))


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"i100",
        b"i+1e",
        b"l4:spame4:spame",
        b"d4:spaci100e",
        b"d1:li1ei1e",
        b"5:short",
        b"d8:announce1:xe",
        b"d4:infoi1e",
        TORRENT + b"0",
    ],
)
def test_torrent_infohash_invalid(data):
    with pytest.raises(ValueError):
        torrent_infohash(data)


@pytest.mark.parametrize("base_url", ["ftp://127.0.0.1:1234", "127.0.0.1:1234", ""])
def test_invalid_base_url(base_url):
    with pytest.raises(ValueError):
        SabnzbdClient(base_url, "key")
    with pytest.raises(ValueError):
        QbittorrentClient(base_url, "user", "pass")


def test_download_error_does_not_contain_api_key():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"status": False, "error": "bad apikey"})
    )
    client = SabnzbdClient(SABNZBD_URL, "TOP-SECRET-KEY", client=httpx.Client(transport=transport))
    with pytest.raises(DownloadError) as excinfo:
        client.add_nzb("a.nzb", b"payload")
    assert "TOP-SECRET-KEY" not in str(excinfo.value)


def test_response_too_large_is_download_error():
    big = b"x" * (5 * 1024 * 1024 + 1)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=big))
    client = SabnzbdClient(SABNZBD_URL, "k", client=httpx.Client(transport=transport))
    with pytest.raises(DownloadError, match="too large"):
        client.status("SABnzbd_nzo_1")


def test_redirects_not_followed():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:1/elsewhere"})

    client = SabnzbdClient(
        SABNZBD_URL, "k", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with pytest.raises(DownloadError):
        client.status("SABnzbd_nzo_1")
    assert seen == ["/api"]
