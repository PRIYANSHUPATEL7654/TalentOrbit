"""Small, dependency-free protections for public token endpoints."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from app.config import settings


class SlidingWindowRateLimiter:
    """In-memory per-client limiter. Adequate for a single backend process."""

    def __init__(self, window_seconds: int = 60):
        self.window_seconds = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


public_rate_limiter = SlidingWindowRateLimiter()


def rate_limit_public(request: Request) -> None:
    """FastAPI dependency limiting anonymous token-based endpoints."""

    client = request.client.host if request.client else "unknown"
    scope = request.url.path.split("/")[3] if request.url.path.count("/") >= 3 else "api"
    if not public_rate_limiter.check(
        f"{scope}:{client}", settings.public_rate_limit_per_minute
    ):
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a moment and try again.",
        )
