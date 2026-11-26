"""FastAPI app: lifespan (DB, seed, scheduler), platform error format, health, metrics, static UI."""

from __future__ import annotations

import hashlib
import logging
import sys
import uuid
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from . import events
from .config import Settings, ensure_admin_token, get_settings
from .db import Base, engine, init_engine, session_scope
from .netpolicy import PolicyError
from .orchestrator import Engine
from .search import init_search
from .security import RedactFilter

log = logging.getLogger("leontv")


def setup_logging(settings: Settings) -> None:
    root = logging.getLogger()
    if any(getattr(h, "_leontv", False) for h in root.handlers):
        return
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        from logging.handlers import RotatingFileHandler

        handlers.append(RotatingFileHandler(settings.logs_dir / "leontv.log", maxBytes=10_000_000, backupCount=5))
    except OSError:
        pass
    redact = RedactFilter(settings.secret_values)
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(redact)
        h._leontv = True  # type: ignore[attr-defined]
        root.addHandler(h)
    root.setLevel(logging.INFO)


def init_db(settings: Settings) -> None:
    init_engine(settings.database_url)
    from . import models  # noqa: F401 - register tables

    Base.metadata.create_all(engine())  # shortcut: create_all + additive migrations; Alembic when schema changes
    from .channels import seed_channels

    with session_scope() as db:
        init_search(db)
        seed_channels(db, settings.config_dir / "channels.json")  # idempotent; UI works before the scheduler runs


def create_app(settings: Settings | None = None, start_scheduler: bool = True) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_dirs()
    setup_logging(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db(settings)
        app.state.engine = Engine(settings)
        if start_scheduler:
            app.state.engine.start()
        log.info(
            "Leon TV started; data dir %s; admin token in %s", settings.data_dir, settings.config_dir / "admin_token"
        )
        yield
        app.state.engine.stop()

    app = FastAPI(
        title="Leon TV Source Architect",
        version=_version(),
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.admin_token = ensure_admin_token(settings)
    # HMAC key for signed media URLs, derived from the admin token, never exposed
    app.state.sign_key = hashlib.sha256(b"leontv-media-url:" + app.state.admin_token.encode()).hexdigest()

    def problem(status: int, code: str, message: str, details=None) -> JSONResponse:
        return JSONResponse(
            {"code": code, "message": message, "details": details or {}, "trace_id": uuid.uuid4().hex},
            status_code=status,
        )

    @app.exception_handler(HTTPException)
    async def http_exc(_: Request, exc: HTTPException):
        return problem(
            exc.status_code,
            {401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict"}.get(exc.status_code, "error"),
            str(exc.detail),
        )

    @app.exception_handler(RequestValidationError)
    async def val_exc(_: Request, exc: RequestValidationError):
        return problem(422, "validation_error", "invalid request", {"errors": exc.errors()[:20]})

    @app.exception_handler(PolicyError)
    async def pol_exc(_: Request, exc: PolicyError):
        return problem(400, "policy_violation", str(exc))

    @app.exception_handler(ValueError)
    async def value_exc(_: Request, exc: ValueError):
        return problem(400, "bad_request", str(exc)[:300])

    @app.middleware("http")
    async def body_limit(request: Request, call_next):
        # 1 MiB for JSON (platform §5); uploads (NZB/torrent/XMLTV) are checked per endpoint
        cl = int(request.headers.get("content-length") or 0)
        limit = 210 * 1024 * 1024 if request.url.path.startswith(("/api/v1/import", "/api/v1/epg")) else 1 << 20
        if cl > limit:
            return problem(413, "payload_too_large", "request body too large")
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        return resp

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        try:
            with session_scope() as db:
                db.execute(text("SELECT 1"))
        except Exception as e:
            return problem(503, "not_ready", f"database: {type(e).__name__}")
        return {"status": "ready"}

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return PlainTextResponse(events.render_metrics(), media_type="text/plain; version=0.0.4")

    from .api.routes import router as api_router
    from .api.routes import stream_router

    app.include_router(api_router)
    app.include_router(stream_router)

    web = Path(str(resources.files("leontv").joinpath("web")))
    app.mount("/static", StaticFiles(directory=web), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _version() -> str:
    try:
        from importlib.metadata import version

        return version("leontv")
    except Exception:
        return "0.1.0"
