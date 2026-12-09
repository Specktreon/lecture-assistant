"""Request context middleware (pure ASGI, so it also works for SSE streams later).

- Accepts a well-formed incoming `X-Request-ID` or generates one, and echoes it back.
- Logs one safe summary line per request: method, path, status, duration.
  No query string (it may carry tickets) and no client IP.
- Turns unhandled exceptions into a generic 500 problem response while the request
  id is still in context.
- Adds security headers to every response. API responses are not cached unless the
  endpoint says otherwise (audio, SSE).
"""

import logging
import re
import time
import uuid
from typing import Final

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from lecture_assistant.core.errors import internal_error_problem, problem_response
from lecture_assistant.core.logging import CONTEXT_VARS, request_id_var

REQUEST_ID_HEADER: Final = "X-Request-ID"
_REQUEST_ID_PATTERN: Final = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

logger = logging.getLogger("lecture_assistant.request")

SECURITY_HEADERS: Final = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "cross-origin",
}
HSTS: Final = "max-age=31536000; includeSubDomains"


def _incoming_request_id(scope: Scope) -> str | None:
    wanted = REQUEST_ID_HEADER.lower().encode()
    for name, value in scope.get("headers", []):
        if name == wanted:
            candidate = value.decode("latin-1")
            return candidate if _REQUEST_ID_PATTERN.match(candidate) else None
    return None


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool = False) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = _incoming_request_id(scope) or uuid.uuid4().hex
        tokens = [var.set(None) for var in CONTEXT_VARS.values()]
        request_id_token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers[REQUEST_ID_HEADER] = request_id
                for name, value in SECURITY_HEADERS.items():
                    # The development API explorer loads its script from a CDN.
                    if name != "Content-Security-Policy" or scope["path"] != "/docs":
                        headers.setdefault(name, value)
                headers.setdefault("Cache-Control", "no-store")
                if self.hsts:
                    headers.setdefault("Strict-Transport-Security", HSTS)
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception:
            logger.exception("request.unhandled_exception")
            if not response_started:
                response = problem_response(internal_error_problem())
                await response(scope, receive, send_with_request_id)
        finally:
            logger.info(
                "request.completed",
                extra={
                    "method": scope.get("method"),
                    "path": _logged_path(scope),
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            request_id_var.reset(request_id_token)
            for var, token in zip(CONTEXT_VARS.values(), tokens, strict=True):
                var.reset(token)


def _logged_path(scope: Scope) -> str | None:
    """The route template when one matched (`/api/v1/audio/{token}`), so secrets in
    paths (signed audio links, lecture link tokens) never reach the logs."""
    route = scope.get("route")
    template = getattr(route, "path", None)
    return template if isinstance(template, str) else scope.get("path")
