import json
import logging

import httpx
import pytest

from lecture_assistant.core.logging import (
    JsonFormatter,
    configure_logging,
    job_id_var,
    lecture_id_var,
)


def _format(record: logging.LogRecord) -> dict[str, object]:
    result: dict[str, object] = json.loads(JsonFormatter("api").format(record))
    return result


def _record(msg: str = "event.happened", **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("test", logging.INFO, __file__, 1, msg, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_formats_one_json_object_with_core_fields() -> None:
    payload = _format(_record())

    assert payload["msg"] == "event.happened"
    assert payload["level"] == "info"
    assert payload["service"] == "api"
    assert str(payload["ts"]).endswith("Z")


def test_includes_context_variables_when_set() -> None:
    lecture_token = lecture_id_var.set("lec-1")
    job_token = job_id_var.set("job-9")
    try:
        payload = _format(_record())
    finally:
        lecture_id_var.reset(lecture_token)
        job_id_var.reset(job_token)

    assert payload["lecture_id"] == "lec-1"
    assert payload["job_id"] == "job-9"
    assert "user_id" not in payload


def test_includes_extra_fields() -> None:
    payload = _format(_record(segment_count=12))

    assert payload["segment_count"] == 12


async def test_request_log_has_no_query_string_or_client_ip(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="lecture_assistant.request"):
        response = await client.get("/healthz?ticket=secret-ticket")

    [record] = [r for r in caplog.records if r.getMessage() == "request.completed"]
    payload = _format(record)
    line = json.dumps(payload)
    assert payload["path"] == "/healthz"
    assert payload["status"] == 200
    assert "secret-ticket" not in line
    assert "127.0.0.1" not in line
    assert response.status_code == 200


async def test_request_log_shows_route_templates_not_path_secrets(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="lecture_assistant.request"):
        await client.get("/api/v1/audio/secret-audio-token")
        await client.get("/no/such/secret-path")

    payloads = [_format(r) for r in caplog.records if r.getMessage() == "request.completed"]
    assert [p["path"] for p in payloads] == ["/api/v1/audio/{token}", "/no/such/secret-path"]
    assert "secret-audio-token" not in json.dumps(payloads)


@pytest.mark.parametrize("outcome", ["[accepted]", "403", "401"])
def test_uvicorn_websocket_access_logs_never_expose_tickets_or_ips(
    outcome: str, capsys: pytest.CaptureFixture[str]
) -> None:
    root = logging.getLogger()
    previous_handlers, previous_level = root.handlers[:], root.level
    try:
        configure_logging("ingest")
        # Repeated app factories must not accumulate filters or drop diagnostics.
        configure_logging("ingest")
        logger = logging.getLogger("uvicorn.error")
        address = "192.0.2.41:51432"
        path = "/ws/v1/record/session?ticket=private-recorder-ticket"
        logger.info(
            '%s - "WebSocket %s" %s',
            address,
            path,
            outcome,
            extra={"color_message": f'\x1b[32m{address} - "WebSocket {path}" {outcome}\x1b[0m'},
        )
        # Some Uvicorn formatting paths keep the full access record in this extra.
        logger.info("WebSocket request", extra={"color_message": f'{address} - "WebSocket {path}"'})
        logger.info("Started server process [%d]", 123)
        logger.error("ASGI WebSocket handshake failed")
    finally:
        root.handlers[:] = previous_handlers
        root.setLevel(previous_level)

    output = capsys.readouterr().out
    assert "private-recorder-ticket" not in output
    assert "192.0.2.41" not in output
    payloads = [json.loads(line) for line in output.splitlines()]
    assert [(payload["level"], payload["msg"]) for payload in payloads] == [
        ("info", "Started server process [123]"),
        ("error", "ASGI WebSocket handshake failed"),
    ]
