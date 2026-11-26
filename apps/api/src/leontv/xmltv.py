"""XMLTV guide parsing (XXE-safe via defusedxml)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import defusedxml.ElementTree as DefusedElementTree

# "YYYYMMDDHHMM[SS][ +-HHMM]" — seconds and offset both optional.
_TIME_RE = re.compile(
    r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?"
    r"(?:\s?([+-])(\d{2}):?(\d{2}))?$"
)
_ONSCREEN_S = re.compile(r"s(\d+)", re.IGNORECASE)
_ONSCREEN_E = re.compile(r"e(\d+)", re.IGNORECASE)


@dataclass
class XmltvChannel:
    id: str
    names: list[str]
    icon: str | None = None


@dataclass
class XmltvProgramme:
    channel: str
    start: datetime          # aware, UTC
    stop: datetime           # aware, UTC
    title: str
    subtitle: str | None = None
    desc: str | None = None
    categories: list[str] = field(default_factory=list)
    season: int | None = None    # 1-based
    episode: int | None = None   # 1-based
    icon: str | None = None


def parse_xmltv_time(value: str, default_tz: str = "Europe/Amsterdam") -> datetime:
    """Parse an XMLTV time string into an aware UTC datetime.

    Without an explicit offset the value is treated as local wall time in
    ``default_tz`` (fold=0, i.e. the first reading of an ambiguous time).
    Raises ValueError for unparseable values or impossible dates.
    """
    m = _TIME_RE.match(value.strip())
    if m is None:
        raise ValueError(f"invalid XMLTV time: {value!r}")
    dt = datetime(
        int(m.group(1)), int(m.group(2)), int(m.group(3)),
        int(m.group(4)), int(m.group(5)), int(m.group(6) or 0),
    )
    if m.group(7):
        sign = 1 if m.group(7) == "+" else -1
        tz = timezone(sign * timedelta(hours=int(m.group(8)), minutes=int(m.group(9))))
    else:
        tz = ZoneInfo(default_tz)
    return dt.replace(tzinfo=tz).astimezone(timezone.utc)


def _text(el) -> str | None:
    """Stripped element text, or None if absent/empty."""
    if el is None or el.text is None:
        return None
    text = el.text.strip()
    return text or None


def _localised(elements) -> str | None:
    """First lang="nl" element text, else the first non-empty one."""
    elements = [e for e in elements if (e.text or "").strip()]
    if not elements:
        return None
    for e in elements:
        if e.get("lang") == "nl":
            return e.text.strip()
    return elements[0].text.strip()


def _xmltv_ns(value: str) -> tuple[int | None, int | None]:
    """Parse "S.E.P" (0-based; parts may be empty or a "a/b" fraction)."""
    parts = value.split(".")

    def one(index: int) -> int | None:
        part = parts[index].split("/")[0].strip() if index < len(parts) else ""
        return int(part) + 1 if part.isdigit() else None

    return one(0), one(1)


def _onscreen(value: str) -> tuple[int | None, int | None]:
    """Parse e.g. "S01E05" into (season, episode)."""
    s = _ONSCREEN_S.search(value)
    e = _ONSCREEN_E.search(value)
    return (int(s.group(1)) if s else None, int(e.group(1)) if e else None)


def _episode_num(el) -> tuple[int | None, int | None] | None:
    """Best (season, episode) from episode-num elements; xmltv_ns wins."""
    nums = el.findall("episode-num")
    ns = next(
        (n for n in nums if n.get("system") == "xmltv_ns" and (n.text or "").strip()),
        None,
    )
    if ns is not None:
        return _xmltv_ns(ns.text.strip())
    onscreen = next(
        (n for n in nums if n.get("system") == "onscreen" and (n.text or "").strip()),
        None,
    )
    if onscreen is not None:
        return _onscreen(onscreen.text.strip())
    return None


def parse_xmltv(
    data: bytes,
    max_bytes: int = 200 * 1024 * 1024,
    default_tz: str = "Europe/Amsterdam",
) -> tuple[list[XmltvChannel], list[XmltvProgramme]]:
    """Parse an XMLTV document into (channels, programmes).

    Programmes with invalid times, missing titles, stop <= start, or no
    determinable stop (missing stop and no following programme on the same
    channel) are skipped. Result is sorted by (channel, start).
    """
    if len(data) > max_bytes:
        raise ValueError(f"XMLTV data too large: {len(data)} bytes (max {max_bytes})")
    root = DefusedElementTree.fromstring(data)

    channels: list[XmltvChannel] = []
    for el in root.iter("channel"):
        cid = el.get("id")
        if not cid:
            continue
        names = [t for t in (_text(n) for n in el.findall("display-name")) if t]
        icon_el = el.find("icon")
        channels.append(
            XmltvChannel(
                id=cid,
                names=names,
                icon=icon_el.get("src") if icon_el is not None else None,
            )
        )

    # (channel, start, stop or None, programme with placeholder stop)
    items: list[tuple[str, datetime, datetime | None, XmltvProgramme]] = []
    for el in root.iter("programme"):
        channel = el.get("channel")
        if not channel:
            continue
        try:
            start = parse_xmltv_time(el.get("start") or "", default_tz)
        except ValueError:
            continue
        stop_attr = el.get("stop")
        if stop_attr:
            try:
                stop: datetime | None = parse_xmltv_time(stop_attr, default_tz)
            except ValueError:
                continue
        else:
            stop = None
        title = _localised(el.findall("title"))
        if not title:
            continue
        season = episode = None
        numbers = _episode_num(el)
        if numbers is not None:
            season, episode = numbers
        icon_el = el.find("icon")
        items.append(
            (
                channel,
                start,
                stop,
                XmltvProgramme(
                    channel=channel,
                    start=start,
                    stop=start,  # placeholder, filled below
                    title=title,
                    subtitle=_localised(el.findall("sub-title") + el.findall("subtitle")),
                    desc=_localised(el.findall("desc")),
                    categories=[
                        t for t in (_text(c) for c in el.findall("category")) if t
                    ],
                    season=season,
                    episode=episode,
                    icon=icon_el.get("src") if icon_el is not None else None,
                ),
            )
        )

    by_channel: dict[str, list[tuple[datetime, datetime | None, XmltvProgramme]]] = {}
    for channel, start, stop, prog in items:
        by_channel.setdefault(channel, []).append((start, stop, prog))

    programmes: list[XmltvProgramme] = []
    for group in by_channel.values():
        group.sort(key=lambda t: t[0])
        for i, (start, stop, prog) in enumerate(group):
            if stop is None:
                # Fill from the next later start; a same-start successor
                # (e.g. a zero-length programme) is not a usable stop.
                stop = next((s for s, _, _ in group[i + 1:] if s > start), None)
            if stop is not None and stop > start:
                prog.stop = stop
                programmes.append(prog)
    programmes.sort(key=lambda p: (p.channel, p.start))
    return channels, programmes
