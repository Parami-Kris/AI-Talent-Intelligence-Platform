"""Small in-memory sliding-window rate limiter.

In-process on purpose, same reasoning as the role cache in auth/dependencies.py:
the Space runs a single Uvicorn worker, so there's no cross-process state to
share, and a restart/redeploy resetting the counters is harmless. No new
dependency (slowapi etc.) needed for a handful of fixed limits.
"""

import threading
import time
from collections import deque

from fastapi import HTTPException, Request

_lock = threading.Lock()
_hits: dict[str, deque[float]] = {}
_MAX_WINDOW_SECONDS = 24 * 60 * 60


def client_ip(request: Request) -> str:
    """Best-effort caller IP behind the Hugging Face proxy.

    Uses the *leftmost* X-Forwarded-For entry (the client as first seen). That
    entry is client-controllable, so a determined attacker can rotate it to
    dodge per-IP limits - but the alternative (rightmost / request.client) can
    collapse every visitor onto one proxy IP and lock out the whole site. Per-IP
    limits here are therefore a speed bump, backed by unspoofable limits where
    it matters: login is also keyed per email, guest creation also has a
    global cap, and LLM routes are keyed per authenticated user.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def hit(key: str, limit: int, window_seconds: float) -> None:
    """Records one hit for `key`; raises 429 if that exceeds `limit` within
    the trailing `window_seconds`. A rejected hit is not recorded, so a
    client hammering past the limit doesn't extend its own lockout.
    """
    now = time.monotonic()
    with _lock:
        bucket = _hits.setdefault(key, deque())
        while bucket and bucket[0] <= now - window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = int(bucket[0] + window_seconds - now) + 1
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait a bit and try again.",
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)
        # Opportunistic cleanup so one-off keys (random IPs/emails) don't
        # accumulate forever - cheap since it only runs past a size threshold.
        # Uses the longest window any limit here uses (1 day), not this call's
        # window, so a short-window call can't wipe a long-window bucket early.
        if len(_hits) > 10_000:
            for stale_key in [k for k, v in _hits.items() if not v or v[-1] <= now - _MAX_WINDOW_SECONDS]:
                del _hits[stale_key]


def reset() -> None:
    """Test helper - clears all counters."""
    with _lock:
        _hits.clear()


def per_ip(name: str, limit: int, window_seconds: float):
    """Dependency factory: limit by caller IP."""

    def _check(request: Request) -> None:
        hit(f"{name}:ip:{client_ip(request)}", limit, window_seconds)

    return _check
