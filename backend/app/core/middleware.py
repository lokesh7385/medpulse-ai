"""Security headers, bounded-memory IP rate limiter, and sanitized error handling."""

from __future__ import annotations

import logging
import time
import uuid
from collections import OrderedDict, deque
from threading import Lock

from fastapi import FastAPI, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

logger = logging.getLogger(__name__)

_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)


def _with_security_headers(request: Request, response: Response) -> Response:
    response.headers["Content-Security-Policy"] = _CSP_POLICY
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Apply strict security headers and bounded per-IP sliding-window rate limits."""

    def __init__(self, app: ASGIApp, rate_limit_per_minute: int = 240, max_keys: int = 5000) -> None:
        super().__init__(app)
        self._limit = max(10, rate_limit_per_minute)
        self._max_keys = max(100, max_keys)
        self._buckets: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()

    def _is_rate_limited(self, client_ip: str) -> bool:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            bucket = self._buckets.get(client_ip)
            if bucket is None:
                if len(self._buckets) >= self._max_keys:
                    self._buckets.popitem(last=False)
                bucket = deque()
                self._buckets[client_ip] = bucket
            else:
                self._buckets.move_to_end(client_ip)

            while bucket and bucket[0] < cutoff:
                bucket.popleft()

            if len(bucket) >= self._limit:
                return True
            bucket.append(now)
            return False

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Use direct socket peer IP; never trust spoofable X-Forwarded-For headers
        client_ip = request.client.host if request.client else "unknown"
        if self._is_rate_limited(client_ip):
            response: Response = JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Rate limit exceeded. Please retry shortly."},
            )
            return _with_security_headers(request, response)

        response = await call_next(request)
        return _with_security_headers(request, response)


def register_exception_handlers(app: FastAPI) -> None:
    """Catch unexpected server exceptions without leaking internal stack traces."""

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
        corr_id = uuid.uuid4().hex[:12]
        logger.error(
            "Unhandled application error; correlation_id=%s",
            corr_id,
            exc_info=(type(_exc), _exc, _exc.__traceback__),
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal error occurred.", "correlation_id": corr_id},
        )
