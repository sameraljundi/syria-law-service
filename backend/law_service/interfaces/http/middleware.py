"""HTTP middleware: correlation ID propagation, tiered rate limiting, and ETag matching."""
from __future__ import annotations

import hashlib
import time
import uuid
from collections import defaultdict
from threading import Lock
from typing import Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from law_service.interfaces.http.auth import AuthError, ConsumerAuthRegistry

_BYPASS_RATE_LIMIT_PATHS = frozenset({"/health", "/ready", "/openapi.json", "/docs", "/redoc"})


def _is_rate_limit_exempt(path: str) -> bool:
    return path in _BYPASS_RATE_LIMIT_PATHS or path == "/" or path.startswith("/dashboard")


def compute_strong_etag(payload_bytes: bytes, salt: str = "") -> str:
    """Return an RFC 9110 quoted strong ETag over response bytes + optional ledger salt."""
    h = hashlib.sha256()
    h.update(payload_bytes)
    if salt:
        h.update(b"|")
        h.update(salt.encode("utf-8"))
    return f'"{h.hexdigest()[:32]}"'


def etag_matches(if_none_match: Optional[str], current_etag: str) -> bool:
    """True iff `If-None-Match` contains `*` or matches `current_etag` (strong or weak)."""
    if not if_none_match:
        return False
    stripped = if_none_match.strip()
    if stripped == "*":
        return True
    norm_target = current_etag.removeprefix("W/").strip()
    for part in stripped.split(","):
        candidate = part.strip().removeprefix("W/").strip()
        if candidate == norm_target:
            return True
    return False


class SlidingWindowRateLimiter:
    """Thread-safe per-consumer sliding-window rate limiter."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window = window_seconds
        self._buckets: dict[str, list[float]] = defaultdict(list)
        self._lock = Lock()

    def check_and_consume(self, consumer_key: str, limit: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            timestamps = [t for t in self._buckets[consumer_key] if t > cutoff]
            if len(timestamps) >= limit:
                self._buckets[consumer_key] = timestamps
                return (False, 0)
            timestamps.append(now)
            self._buckets[consumer_key] = timestamps
            return (True, max(0, limit - len(timestamps)))


class CorrelationAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Attaches `X-Correlation-ID` and enforces per-consumer tier rate limits."""

    def __init__(
        self,
        app,
        *,
        auth_registry: ConsumerAuthRegistry,
        rate_limiter: Optional[SlidingWindowRateLimiter] = None,
        invalid_key_limit_per_minute: Optional[int] = None,
    ) -> None:
        super().__init__(app)
        self._auth = auth_registry
        self._limiter = rate_limiter or SlidingWindowRateLimiter()
        if invalid_key_limit_per_minute is None:
            import os

            raw_limit = (os.getenv("LAW_SERVICE_INVALID_KEY_RATE_LIMIT_PER_MINUTE") or "20").strip()
            try:
                invalid_key_limit_per_minute = max(1, int(raw_limit))
            except ValueError:
                invalid_key_limit_per_minute = 20
        self._invalid_key_limit = max(1, int(invalid_key_limit_per_minute))

    async def dispatch(self, request: Request, call_next):
        correlation_id = (request.headers.get("x-correlation-id") or "").strip() or str(uuid.uuid4())
        request.state.correlation_id = correlation_id

        rate_headers: dict[str, str] = {}
        if not _is_rate_limit_exempt(request.url.path):
            try:
                principal = self._auth.resolve_principal(
                    x_api_key=request.headers.get("x-api-key"),
                    authorization=request.headers.get("authorization"),
                    require_authenticated=False,
                )
                bucket_key = principal.consumer_id
                if bucket_key == "anonymous-public" and request.client:
                    bucket_key = f"anon:{request.client.host}"
                allowed, remaining = self._limiter.check_and_consume(
                    bucket_key,
                    principal.rate_limit_per_minute,
                )
                rate_headers["X-RateLimit-Limit"] = str(principal.rate_limit_per_minute)
                rate_headers["X-RateLimit-Remaining"] = str(remaining)
                if not allowed:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Consumer rate limit exceeded",
                            "correlation_id": correlation_id,
                        },
                        headers={
                            "Retry-After": "60",
                            "X-Correlation-ID": correlation_id,
                            **rate_headers,
                        },
                    )
            except AuthError:
                client_host = request.client.host if request.client else "unknown"
                allowed, remaining = self._limiter.check_and_consume(
                    f"invalid_key:{client_host}",
                    self._invalid_key_limit,
                )
                rate_headers["X-RateLimit-Limit"] = str(self._invalid_key_limit)
                rate_headers["X-RateLimit-Remaining"] = str(remaining)
                if not allowed:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Too many invalid API key attempts",
                            "correlation_id": correlation_id,
                        },
                        headers={
                            "Retry-After": "60",
                            "X-Correlation-ID": correlation_id,
                            **rate_headers,
                        },
                    )
                # Otherwise let route dependency raise structured 401

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        for k, v in rate_headers.items():
            response.headers.setdefault(k, v)
        return response
