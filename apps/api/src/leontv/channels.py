"""Channel registry (factual seed + user channels) and natural-language channel resolution."""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Channel


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = text.replace("&", " en ").replace("+", " plus ")
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def compact(text: str) -> str:
    return normalize(text).replace(" ", "")


# ---- seed -----------------------------------------------------------------------------------------------
def load_seed() -> list[dict[str, Any]]:
    return json.loads(resources.files("leontv").joinpath("data/channels_nl.json").read_text("utf-8"))


def seed_channels(db: Session, user_file: Path | None = None) -> int:
    """Insert seed channels that do not exist yet; user channels.json (optional) adds/overrides. Idempotent."""
    rows = load_seed()
    if user_file and user_file.exists():
        data = json.loads(user_file.read_text("utf-8"))
        rows += [dict(c, custom=True) for c in data.get("channels", data if isinstance(data, list) else [])]
    added = 0
    for c in rows:
        cid = str(c.get("id") or c.get("slug") or "").strip().lower()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", cid):
            continue
        ch = db.get(Channel, cid)
        if ch is None:
            ch = Channel(id=cid, name=c["name"])
            db.add(ch)
            added += 1
        elif not c.get("custom"):
            continue  # keep user edits on existing seed rows
        ch.name = c["name"]
        ch.country = c.get("country", "NL")
        ch.epg_id = c.get("epg_id") or cid
        ch.category = c.get("category", "general")
        ch.language = c.get("language", "nl")
        ch.aliases = [normalize(a) for a in c.get("aliases", []) if normalize(a)]
        ch.tags = list(dict.fromkeys([ch.category, *c.get("tags", [])]))
        ch.is_custom = bool(c.get("custom"))
        if "favorite" in c:
            ch.is_favorite = bool(c["favorite"])
    db.flush()
    return added


# ---- resolution -----------------------------------------------------------------------------------------
GROUPS = {
    "news": ("nieuws", "news", "journaal"),
    "regional": ("regionale", "regionaal", "regional", "regio"),
    "sports": ("sport", "sports"),
    "kids": ("kinder", "kids", "kinderen", "jeugd"),
    "public": ("publieke", "public", "npo"),
    "commercial": ("commerciele", "commercial"),
}
_GROUP_WORD = "|".join(sorted({w for ws in GROUPS.values() for w in ws}, key=len, reverse=True))
_GROUP_RE = re.compile(
    rf"\b(?:(?:alle|all|de|the)\s+)?({_GROUP_WORD})\s*(?:zenders|kanalen|channels|zender)\b"
    rf"|\b(?:alle|all)\s+({_GROUP_WORD})\b(?!\s*\d)"
)
_RECORD_ALL = re.compile(r"\b(neem alles op|alles opnemen|record everything|record all|alles op)\b")
_JELLYFIN = re.compile(r"\bjelly\s*(fin|leon)\b")
_FILLER = {
    "a",
    "aan",
    "add",
    "all",
    "alle",
    "alles",
    "also",
    "and",
    "bij",
    "channel",
    "channels",
    "daar",
    "daarnaast",
    "dan",
    "dat",
    "de",
    "die",
    "een",
    "en",
    "er",
    "erin",
    "erbij",
    "everything",
    "fin",
    "from",
    "graag",
    "het",
    "i",
    "ik",
    "in",
    "it",
    "jelly",
    "jellyfin",
    "kanaal",
    "kanalen",
    "leon",
    "like",
    "maar",
    "me",
    "met",
    "mij",
    "mijn",
    "my",
    "naar",
    "neem",
    "ook",
    "op",
    "opnemen",
    "please",
    "plus",
    "publiceer",
    "put",
    "record",
    "send",
    "stuur",
    "the",
    "them",
    "these",
    "they",
    "those",
    "to",
    "toe",
    "toevoegen",
    "verder",
    "voeg",
    "voor",
    "want",
    "wil",
    "with",
    "would",
    "ze",
    "zender",
    "zenders",
    "zet",
    "zetten",
}


@dataclass
class ResolveResult:
    resolved: list[dict[str, Any]] = field(default_factory=list)
    ambiguous: list[dict[str, Any]] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    intents: dict[str, Any] = field(default_factory=dict)

    def add(self, text: str, ch: Channel, via: str) -> None:
        if all(r["channel_id"] != ch.id for r in self.resolved):
            self.resolved.append({"input": text, "channel_id": ch.id, "name": ch.name, "via": via})


def _names(ch: Channel) -> list[str]:
    return list(dict.fromkeys([normalize(ch.name), normalize(ch.id), *ch.aliases]))


def resolve_one(text: str, channels: list[Channel]) -> tuple[str, list[dict[str, Any]]]:
    """('resolved'|'ambiguous'|'unknown', options sorted by score)."""
    n, c = normalize(text), compact(text)
    if not n:
        return "unknown", []
    exact = [ch for ch in channels if n in _names(ch) or c in {x.replace(" ", "") for x in _names(ch)}]
    if len(exact) == 1:
        return "resolved", [{"id": exact[0].id, "name": exact[0].name, "score": 1.0}]
    if len(exact) > 1:
        return "ambiguous", [{"id": ch.id, "name": ch.name, "score": 1.0} for ch in exact]
    # prefix: "npo" / "rtl" -> several channels
    prefix = (
        [ch for ch in channels if any(x.startswith(n + " ") or x.replace(" ", "").startswith(c) for x in _names(ch))]
        if len(c) >= 2
        else []
    )
    scored = []
    for ch in channels:
        best = max(difflib.SequenceMatcher(None, c, x.replace(" ", "")).ratio() for x in _names(ch))
        scored.append((best, ch))
    scored.sort(key=lambda t: -t[0])
    if scored and scored[0][0] >= 0.88 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08) and not prefix:
        ch = scored[0][1]
        return "resolved", [{"id": ch.id, "name": ch.name, "score": round(scored[0][0], 3)}]
    opts = {ch.id: {"id": ch.id, "name": ch.name, "score": 0.7} for ch in prefix}
    for sc, ch in scored[:5]:
        if sc >= 0.6:
            opts.setdefault(ch.id, {"id": ch.id, "name": ch.name, "score": round(sc, 3)})
    if opts:
        return "ambiguous", sorted(opts.values(), key=lambda o: -o["score"])[:8]
    return "unknown", []


def resolve_text(text: str, channels: list[Channel]) -> ResolveResult:
    """Parse "NPO 1, NPO 2, RTL 4, SBS6 en alle nieuwszenders. Neem alles op en zet het in Jellyfin"."""
    res = ResolveResult()
    work = " " + normalize(text) + " "
    if _RECORD_ALL.search(work):
        res.intents["plan_mode"] = "record_all"
    if _JELLYFIN.search(work):
        res.intents["publish_to_jellyfin"] = True
    work = _RECORD_ALL.sub(" ", work)

    # 1. groups ("alle nieuwszenders")
    def group(m: re.Match) -> str:
        word = m.group(1) or m.group(2)
        tag = next(t for t, ws in GROUPS.items() if word in ws)
        for ch in channels:
            if tag in (ch.tags or []) and ch.is_active:
                res.add(m.group(0).strip(), ch, f"group:{tag}")
        return " , "

    work = _GROUP_RE.sub(group, work)

    # 2. exact names/aliases, longest first, on word boundaries
    table = sorted(((x, ch) for ch in channels for x in _names(ch) if len(x) >= 2), key=lambda t: -len(t[0]))
    for alias, ch in table:
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])")
        if pat.search(work):
            res.add(alias, ch, "name")
            work = pat.sub(" , ", work)

    # 3. leftovers -> fuzzy / ambiguous / unknown
    for chunk in re.split(r"\s*,\s*|\s+(?:en|and|ook|plus)\s+", work):
        words = [w for w in chunk.split() if w not in _FILLER]
        if not words:
            continue
        piece = " ".join(words)
        status, opts = resolve_one(piece, channels)
        if status == "resolved":
            res.add(piece, next(ch for ch in channels if ch.id == opts[0]["id"]), "fuzzy")
        elif status == "ambiguous":
            res.ambiguous.append({"input": piece, "options": opts})
        else:
            res.unknown.append(piece)
    return res


def all_channels(db: Session) -> list[Channel]:
    return list(db.scalars(select(Channel).where(Channel.is_active.is_(True)).order_by(Channel.name)))
