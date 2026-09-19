"""Request-scoped logging context.

Every request gets an id (honouring an inbound ``X-Request-ID`` so a trace
survives across services), every log line emitted while handling it carries
that id, and the response echoes it back.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

import structlog
from researchlens_core.logging import get_logger, new_request_id, request_context
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"

log = get_logger(__name__)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or new_request_id()
        started = time.perf_counter()

        with request_context(request_id):
            structlog.contextvars.bind_contextvars(
                request_id=request_id,
                method=request.method,
                path=request.url.path,
            )
            request.state.request_id = request_id
            try:
                response = await call_next(request)
            except Exception:
                log.exception(
                    "request.failed", duration_ms=round((time.perf_counter() - started) * 1000, 2)
                )
                structlog.contextvars.clear_contextvars()
                raise

            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            # Health checks run every few seconds; keep them out of the stream.
            if not request.url.path.startswith("/health"):
                log.info(
                    "request.completed",
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                )
            response.headers[REQUEST_ID_HEADER] = request_id
            structlog.contextvars.clear_contextvars()
            return response
