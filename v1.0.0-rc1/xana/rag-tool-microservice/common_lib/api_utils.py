# Copyright (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0

"""FastAPI helpers shared by ingestion-service and retrieval-service:
API-key authentication, request limits and client-safe error responses."""

from __future__ import annotations

import hmac
import logging
import threading
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

from common_lib.logger import get_logger, log_safe
from common_lib.settings import settings

# Routes reachable without an API key (liveness/readiness probes).
PUBLIC_PATHS = frozenset({"/health", "/ready"})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

SCOPE_WRITE = "write"
SCOPE_READ = "read"

audit_logger = get_logger("rag.audit")


def _presented_key(request: Request) -> str | None:
    key = request.headers.get("x-api-key")
    if key:
        return key
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        return token.strip()
    return None


def _key_matches(presented: str, expected: Optional[str]) -> bool:
    return bool(expected) and hmac.compare_digest(presented.encode(), expected.encode())


def caller_scope(request: Request) -> str | None:
    """Scope granted by the presented key; ``None`` when it matches no key."""
    presented = _presented_key(request)
    if presented is None:
        return None
    if _key_matches(presented, settings.API_KEY):
        return SCOPE_WRITE
    if _key_matches(presented, settings.API_READ_KEY):
        return SCOPE_READ
    return None


def is_authorized(request: Request) -> bool:
    """Whether the caller may see non-public details on a public route."""
    return settings.AUTH_DISABLED or caller_scope(request) is not None


def _authenticate(request: Request, read_key_allowed: bool) -> None:
    if settings.AUTH_DISABLED or request.url.path in PUBLIC_PATHS:
        return
    scope = caller_scope(request)
    if scope is None:
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if scope == SCOPE_READ and not read_key_allowed:
        raise HTTPException(status_code=403, detail="This API key is read-only")
    if request.method not in _SAFE_METHODS:
        audit_logger.info(
            "%s %s scope=%s client=%s",
            request.method,
            log_safe(request.url.path),
            scope,
            request.client.host if request.client else "-",
        )


def require_api_key(request: Request) -> None:
    """App-wide dependency for services that change data: the read-only key
    is limited to safe methods. Fails closed when no key is configured,
    unless AUTH_DISABLED is set explicitly."""
    _authenticate(request, read_key_allowed=request.method in _SAFE_METHODS)


def require_read_access(request: Request) -> None:
    """App-wide dependency for read-only services: either key may call every
    route (POST included, queries carry their parameters in the body)."""
    _authenticate(request, read_key_allowed=True)


def log_auth_mode(logger: logging.Logger) -> None:
    """Log once at startup how this service is protected."""
    if settings.AUTH_DISABLED:
        logger.warning(
            "AUTH_DISABLED is set — endpoints are open to anyone who can reach "
            "this port; only network isolation protects them."
        )
    elif settings.API_KEY:
        logger.info("API key authentication enabled")
    else:
        logger.error(
            "API_KEY is not set — all requests except /health and /ready are rejected. "
            "Set API_KEY, or AUTH_DISABLED=true to run without authentication."
        )


def api_docs_kwargs() -> Dict[str, Any]:
    """FastAPI kwargs for /docs, /redoc and /openapi.json: off unless
    ENABLE_API_DOCS is set. They are plain routes that an API key dependency
    doesn't cover, and they map out the whole API."""
    if settings.ENABLE_API_DOCS:
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


class _RateLimitWindow:
    """Fixed-window request counter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._window = 0
        self._count = 0

    def exceeded(self, limit: int, now: int) -> bool:
        with self._lock:
            if now // 60 != self._window:
                self._window, self._count = now // 60, 0
            self._count += 1
            return self._count > limit


_rate_limit_window = _RateLimitWindow()


def rate_limit(request: Request) -> None:
    """App-wide dependency: limit data-changing and paid-backend calls, per
    process. A coarse guard against runaway clients driving up embedding/VLM
    costs: all callers share one key, so there is nothing finer to limit by."""
    limit = settings.RATE_LIMIT_PER_MINUTE
    if limit <= 0 or request.method in _SAFE_METHODS:
        return
    now = int(time.time())
    if _rate_limit_window.exceeded(limit, now):
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(60 - now % 60)},
        )


class BodySizeLimitMiddleware:
    """Reject request bodies above ``max_bytes`` with 413 before they are
    buffered in memory, whether or not Content-Length is honest."""

    def __init__(self, app: Any, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > self.max_bytes:
            await self._reject(send)
            return

        received = 0

        async def limited_receive() -> Dict[str, Any]:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_bytes:
                # FastAPI passes HTTPException through its body parsing.
                raise HTTPException(status_code=413, detail="Request body too large")
            return message

        await self.app(scope, limited_receive, send)

    @staticmethod
    async def _reject(send: Any) -> None:
        body = b'{"detail":"Request body too large"}'
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def internal_error(logger: logging.Logger, message: str, exc: Exception) -> HTTPException:
    """Log ``exc`` server-side and return a generic 500 for the client.

    The raw exception text (paths, SQL, library internals) stays in the
    server log; the client only gets ``message`` plus a correlation id to
    quote when asking an operator to look it up.
    """
    error_id = uuid.uuid4().hex[:12]
    logger.error("%s [error_id=%s]: %s", message, error_id, exc, exc_info=exc)
    return HTTPException(
        status_code=500, detail={"message": message, "error_id": error_id}
    )
