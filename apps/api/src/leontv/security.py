"""Auth (admin/API tokens with roles), signed media URLs, log redaction."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import time

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import ApiToken

ROLES = {"viewer": 0, "recorder": 1, "admin": 2}


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Principal:
    def __init__(self, name: str, role: str):
        self.name, self.role = name, role

    def allows(self, role: str) -> bool:
        return ROLES[self.role] >= ROLES[role]


def _token_from_request(request: Request, allow_query: bool) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    if allow_query:
        return request.query_params.get("token")
    return None


def authenticate(request: Request, db: Session, allow_query: bool = False) -> Principal | None:
    token = _token_from_request(request, allow_query)
    if not token:
        return None
    admin = request.app.state.admin_token
    if hmac.compare_digest(token.encode(), admin.encode()):
        return Principal("admin", "admin")
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token), ApiToken.revoked.is_(False)))
    return Principal(row.name, row.role) if row else None


def require(role: str, allow_query: bool = False):
    """FastAPI dependency: caller must have at least `role`. Query-token only for M3U/XMLTV/HLS consumers."""

    def dep(request: Request, db: Session = Depends(get_db)) -> Principal:
        p = authenticate(request, db, allow_query)
        if p is None:
            raise HTTPException(401, "authentication required")
        if not p.allows(role):
            raise HTTPException(403, f"role '{role}' required")
        return p

    return dep


# ---- signed media URLs (short-lived, no raw paths exposed) ------------------------------------------
def sign(key: str, resource: str, ttl_s: int = 3600, now: float | None = None) -> str:
    exp = int((now or time.time()) + ttl_s)
    mac = hmac.new(key.encode(), f"{resource}:{exp}".encode(), hashlib.sha256).digest()
    return f"{exp}.{base64.urlsafe_b64encode(mac[:18]).decode()}"


def verify_signature(key: str, resource: str, sig: str, now: float | None = None) -> bool:
    try:
        exp_s, _ = sig.split(".", 1)
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < (now or time.time()):
        return False
    expected = sign(key, resource, 0, now=exp)  # same exp -> same mac
    return hmac.compare_digest(expected, sig)


# ---- log redaction ------------------------------------------------------------------------------------
class RedactFilter(logging.Filter):
    """Replaces known secret values and URL credentials/token params in every log record."""

    def __init__(self, secrets_fn):
        super().__init__()
        self._secrets_fn = secrets_fn

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        red = redact(msg, self._secrets_fn())
        if red != msg:
            record.msg, record.args = red, ()
        return True


def redact(text: str, secrets: list[str]) -> str:
    import re

    for s in secrets:
        if s:
            text = text.replace(s, "***")
    text = re.sub(r"(?i)(://[^/\s:@]+:)[^@\s/]+@", r"\1***@", text)  # user:pass@host
    return re.sub(r"(?i)([?&](?:token|api_?key|apikey|password|pass|auth|sig|key)=)[^&\s\"']+", r"\1***", text)
