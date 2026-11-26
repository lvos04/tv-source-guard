"""In-process event bus (WebSocket /ws/events), Prometheus-style counters and audit log."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
from collections import defaultdict, deque
from typing import Any

from .db import session_scope, utcnow
from .models import AuditEvent

log = logging.getLogger("leontv.events")

_lock = threading.Lock()
_subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()
recent: deque[dict[str, Any]] = deque(maxlen=200)
counters: dict[str, float] = defaultdict(float)
gauges: dict[str, float] = {}


def emit(event_type: str, **payload: Any) -> None:
    """Thread-safe; callable from worker threads and async code."""
    ev = {"type": event_type, "at": utcnow().isoformat(), **payload}
    with _lock:
        recent.append(ev)
        subs = list(_subscribers)
    counters[f'leon_tv_events_total{{type="{event_type}"}}'] += 1
    log.info("event %s %s", event_type, json.dumps(payload, default=str)[:500])
    for loop, q in subs:
        with contextlib.suppress(RuntimeError):  # loop closed
            loop.call_soon_threadsafe(q.put_nowait, ev)


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    with _lock:
        _subscribers.add((asyncio.get_running_loop(), q))
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    with _lock:
        for item in [s for s in _subscribers if s[1] is q]:
            _subscribers.discard(item)


def inc(name: str, value: float = 1.0) -> None:
    counters[name] += value


def set_gauge(name: str, value: float) -> None:
    gauges[name] = value


def render_metrics() -> str:
    lines = [f"{k} {v}" for k, v in sorted(counters.items())]
    lines += [f"{k} {v}" for k, v in sorted(gauges.items())]
    return "\n".join(lines) + "\n"


def audit(actor: str, action: str, **detail: Any) -> None:
    with session_scope() as s:
        s.add(AuditEvent(actor=actor, action=action, detail=json.loads(json.dumps(detail, default=str))))
