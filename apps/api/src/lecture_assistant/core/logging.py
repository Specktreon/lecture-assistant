"""Structured JSON logging.

One JSON object per line on stdout. Context fields (request_id, user_id, lecture_id,
job_id) come from context variables, so call sites never pass them by hand.

Never log audio, transcript text or personal data (email, name, IP address). Pass only
identifiers and counts in `extra`.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
user_id_var: ContextVar[str | None] = ContextVar("user_id", default=None)
lecture_id_var: ContextVar[str | None] = ContextVar("lecture_id", default=None)
job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)

CONTEXT_VARS: Final[dict[str, ContextVar[str | None]]] = {
    "request_id": request_id_var,
    "user_id": user_id_var,
    "lecture_id": lecture_id_var,
    "job_id": job_id_var,
}

# Attributes every LogRecord has; anything else on a record came from `extra=`.
_RESERVED_ATTRS: Final[frozenset[str]] = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys() | {"message", "asctime"}
)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname.lower(),
            "service": self._service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, var in CONTEXT_VARS.items():
            value = var.get()
            if value is not None:
                payload[key] = value
        payload.update(
            {
                key: value
                for key, value in vars(record).items()
                if key not in _RESERVED_ATTRS and not key.startswith("_")
            }
        )
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class UvicornWebSocketAccessFilter(logging.Filter):
    """Uvicorn emits WebSocket access records on its error logger as well.

    Disabling uvicorn.access does not cover these INFO records. Suppress the whole
    record, including color_message extras, rather than retaining a ticket or IP
    in another field. Operational messages and actual errors remain available.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != "uvicorn.error" or record.levelno > logging.INFO:
            return True
        messages = (record.getMessage(), getattr(record, "color_message", ""))
        return not any(
            isinstance(message, str) and ' - "WebSocket ' in message for message in messages
        )


def configure_logging(service: str, level: str = "INFO") -> None:
    """Route all logging (ours, uvicorn, arq) through one JSON handler on stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    for name in ("uvicorn", "uvicorn.error", "arq"):
        lib_logger = logging.getLogger(name)
        lib_logger.handlers.clear()
        lib_logger.propagate = True
    # uvicorn's access log records client IPs and query strings (which may carry
    # tickets). Our request middleware logs a safe summary instead.
    logging.getLogger("uvicorn.access").disabled = True
    websocket_logger = logging.getLogger("uvicorn.error")
    if not any(isinstance(item, UvicornWebSocketAccessFilter) for item in websocket_logger.filters):
        websocket_logger.addFilter(UvicornWebSocketAccessFilter())
    # httpx logs full request URLs at INFO; Supabase Auth URLs carry redirect links with
    # invitation tokens.
    logging.getLogger("httpx").setLevel(logging.WARNING)
