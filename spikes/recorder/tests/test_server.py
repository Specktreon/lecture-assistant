import json
import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import recorder_spike.server as server
from recorder_spike.server import create_app


def frame(seq: int) -> bytes:
    return struct.pack(">I", seq) + b"\x01\x00" * 1600


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(server, "ACK_INTERVAL_S", 0.05)
    return TestClient(create_app(tmp_path))


def hello(ws: object) -> int:
    ws.send_text(json.dumps({"type": "hello", "codec": "pcm16", "rate": 16000}))  # type: ignore[attr-defined]
    reply = ws.receive_json()  # type: ignore[attr-defined]
    assert reply["type"] == "hello_ack"
    return int(reply["next_seq"])


def test_serves_the_phone_page(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "Recorder spike" in response.text
    assert client.get("/static/worklet.js").status_code == 200


def test_reconnect_resumes_and_stop_reports_gaps(client: TestClient, tmp_path: Path) -> None:
    sid = "abcd1234-session"
    with client.websocket_connect(f"/ws/record/{sid}") as ws:
        assert hello(ws) == 0
        for seq in (0, 1, 3):
            ws.send_bytes(frame(seq))
        assert ws.receive_json() == {"type": "ack", "seq": 1}

    # Phone reconnects: server asks for everything from frame 2.
    with client.websocket_connect(f"/ws/record/{sid}") as ws:
        assert hello(ws) == 2
        ws.send_bytes(frame(2))
        ws.send_bytes(frame(3))  # duplicate resend: ignored
        ws.send_text(
            json.dumps({"type": "event", "name": "visibility", "detail": {"state": "hidden"}})
        )
        ws.send_text(json.dumps({"type": "stop"}))
        stopped = next(m for m in iter(ws.receive_json, None) if m["type"] == "stopped")

    assert stopped["duration_ms"] == 400
    assert stopped["network_gaps"] == []
    assert stopped["duplicates_ignored"] == 1
    assert stopped["connections"] == 2
    assert (tmp_path / sid / "audio.wav").is_file()
    report = json.loads((tmp_path / sid / "gaps.json").read_text("utf-8"))
    assert "visibility" in [e["name"] for e in report["events"]]


def test_rejects_bad_session_id(client: TestClient) -> None:
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/record/bad!id") as ws:
        ws.receive_json()


def test_bad_frame_is_logged_not_fatal(client: TestClient, tmp_path: Path) -> None:
    sid = "abcd1234-badframe"
    with client.websocket_connect(f"/ws/record/{sid}") as ws:
        hello(ws)
        ws.send_bytes(b"\x00\x01")
        ws.send_bytes(frame(0))
        ws.send_text(json.dumps({"type": "stop"}))
        stopped = next(m for m in iter(ws.receive_json, None) if m["type"] == "stopped")

    assert stopped["frames_received"] == 1
