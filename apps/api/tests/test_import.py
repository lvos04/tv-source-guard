"""Import route: local file (+ sidecar subtitles) and NZB via a fake SABnzbd on 127.0.0.1. No external services."""

from __future__ import annotations

import json
import subprocess
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from conftest import needs_ffmpeg, wait_for
from fastapi.testclient import TestClient
from leontv import importer
from leontv.main import create_app


def _client(settings):
    app = create_app(settings, start_scheduler=False)
    c = TestClient(app)
    c.__enter__()
    c.headers["Authorization"] = f"Bearer {app.state.admin_token}"
    return c


def _video(path: Path, seconds: int = 65) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=160x90:rate=5:d={seconds}",
         "-f", "lavfi", "-i", f"sine=d={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
         str(path)],
        check=True,
        timeout=120,
    )  # fmt: skip
    return path


class _FakeSab(BaseHTTPRequestHandler):
    storage = ""
    added: ClassVar[list[bytes]] = []

    def log_message(self, format, *args):
        pass

    def _send(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        _FakeSab.added.append(self.rfile.read(int(self.headers["Content-Length"])))
        self._send({"status": True, "nzo_ids": ["SABnzbd_nzo_t1"]})

    def do_GET(self):
        assert "apikey=sabgeheim" in self.path
        if "mode=queue" in self.path:
            self._send({"queue": {"slots": []}})
        else:
            slot = {"nzo_id": "SABnzbd_nzo_t1", "status": "Completed", "storage": _FakeSab.storage}
            self._send({"history": {"slots": [slot]}})


@needs_ffmpeg
def test_local_file_import_with_subtitles(settings):
    c = _client(settings)
    v = _video(settings.downloads_dir / "NPO 1 2026-11-20 20.00 Testprogramma.mp4")
    v.with_suffix(".srt").write_text("1\n00:00:01,000 --> 00:00:03,000\nOndertiteling over zeehonden\n", "utf-8")
    r = c.post("/api/v1/import/file", json={"path": str(v)})
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "ready", job
    m = c.get(f"/api/v1/media/{job['media_ids'][0]}").json()
    assert m["channel_id"] == "npo1" and m["origin"] == "import"
    assert "zeehonden" in c.get("/api/v1/search", params={"q": "zeehonden"}).text
    # paths outside the import volumes are refused, not read
    r = c.post("/api/v1/import/file", json={"path": "/etc/passwd"})
    assert r.status_code in (400, 201) and (r.status_code == 400 or r.json()["status"] == "failed")
    c.__exit__(None, None, None)


def test_zip_slip_is_ignored(settings):
    z = settings.downloads_dir / "pak.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../../ontsnapt.mp4", b"x")
        zf.writestr("goed.mp4", b"x")
    out = importer.find_videos(z, settings)
    assert [p.name for p in out] == ["goed.mp4"]
    assert not (settings.downloads_dir.parent / "ontsnapt.mp4").exists()


@needs_ffmpeg
def test_nzb_via_fake_sabnzbd(settings):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeSab)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        done = _video(settings.downloads_dir / "complete" / "RTL.4.2026-11-21.Nieuws" / "nieuws.mkv")
        _FakeSab.storage = "/sab/complete/RTL.4.2026-11-21.Nieuws"  # path as SABnzbd sees it
        settings.sabnzbd = {
            "url": f"http://127.0.0.1:{srv.server_port}",
            "api_key": "sabgeheim",
            "category": "leontv",
            "path_map": {"/sab/complete": str(done.parent.parent)},
        }
        c = _client(settings)
        nzb = b'<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"></nzb>'
        r = c.post("/api/v1/import/nzb", files={"file": ("RTL.4.2026-11-21.Nieuws.nzb", nzb, "application/x-nzb")})
        assert r.status_code == 201, r.text
        job = r.json()
        assert job["status"] == "downloading" and b"<nzb" in _FakeSab.added[0]
        importer.poll_jobs(settings)
        job = wait_for(lambda: (j := c.get(f"/api/v1/import/jobs/{job['id']}").json())["status"] != "downloading" and j)
        assert job["status"] == "ready", job
        m = c.get(f"/api/v1/media/{job['media_ids'][0]}").json()
        assert m["channel_id"] == "rtl4" and m["origin"] == "import"
        assert "sabgeheim" not in c.get("/api/v1/import/jobs").text
        c.__exit__(None, None, None)
    finally:
        srv.shutdown()
