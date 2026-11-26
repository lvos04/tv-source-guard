"""Local search over recordings: SQLite FTS5 (title, show, description, topics, transcript); LIKE fallback."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from .models import MediaFile

_MAX_TRANSCRIPT = 2_000_000


def init_search(db: Session) -> None:
    if db.bind.dialect.name == "sqlite":
        db.execute(
            text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5("
                "title, show_title, description, topics, transcript, tokenize='unicode61 remove_diacritics 2')"
            )
        )


def _fts(db: Session) -> bool:
    return db.bind.dialect.name == "sqlite"


def _transcript(mf: MediaFile) -> str:
    if mf.transcript_path and Path(mf.transcript_path).is_file():
        return Path(mf.transcript_path).read_text("utf-8", errors="replace")[:_MAX_TRANSCRIPT]
    return ""


def index_media(db: Session, mf: MediaFile) -> None:
    if not _fts(db):
        return
    db.execute(text("DELETE FROM media_fts WHERE rowid = :id"), {"id": mf.id})
    db.execute(
        text(
            "INSERT INTO media_fts(rowid, title, show_title, description, topics, transcript) "
            "VALUES (:id, :t, :s, :d, :tp, :tr)"
        ),
        {
            "id": mf.id,
            "t": mf.title,
            "s": mf.show_title,
            "d": mf.description or "",
            "tp": " ".join(mf.topics or []),
            "tr": _transcript(mf),
        },
    )


def remove_media(db: Session, media_id: int) -> None:
    if _fts(db):
        db.execute(text("DELETE FROM media_fts WHERE rowid = :id"), {"id": media_id})


def _fts_query(q: str) -> str:
    words = re.findall(r"\w+", q, flags=re.UNICODE)[:12]
    return " ".join(f'"{w}"*' for w in words)  # quoted terms: no FTS syntax injection


def search(
    db: Session,
    q: str = "",
    channel_id: str | None = None,
    show: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    stmt = select(MediaFile).where(MediaFile.status != "deleted")
    snippets: dict[int, str] = {}
    if q.strip():
        if _fts(db) and _fts_query(q):
            rows = db.execute(
                text(
                    "SELECT rowid, snippet(media_fts, -1, '[', ']', '…', 12) FROM media_fts "
                    "WHERE media_fts MATCH :q ORDER BY rank LIMIT 500"
                ),
                {"q": _fts_query(q)},
            ).all()
            snippets = {r[0]: r[1] for r in rows}
            stmt = stmt.where(MediaFile.id.in_(list(snippets) or [-1]))
        else:
            like = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(MediaFile.title.ilike(like), MediaFile.show_title.ilike(like), MediaFile.description.ilike(like))
            )
    if channel_id:
        stmt = stmt.where(MediaFile.channel_id == channel_id)
    if show:
        stmt = stmt.where(MediaFile.show_title.ilike(f"%{show}%"))
    if date_from:
        stmt = stmt.where(MediaFile.air_date >= date_from)
    if date_to:
        stmt = stmt.where(MediaFile.air_date < date_to)
    rows = list(db.scalars(stmt.order_by(MediaFile.air_date.desc()).limit(min(max(limit, 1), 200))))
    if snippets:
        order = list(snippets)
        rows.sort(key=lambda m: order.index(m.id))
    return [
        {
            "id": m.id,
            "title": m.title,
            "show_title": m.show_title,
            "channel_id": m.channel_id,
            "air_date": m.air_date.isoformat() if m.air_date else None,
            "topics": m.topics,
            "completeness": m.completeness,
            "snippet": snippets.get(m.id),
        }
        for m in rows
    ]
