"""The recorder WebSocket end to end, through the real `ingest` app."""

import json
import uuid
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import StarletteDeprecationWarning
from starlette.websockets import WebSocketDisconnect

from lecture_assistant.core.config import Settings
from lecture_assistant.entrypoints.ingest import create_app as create_ingest_app
from lecture_assistant.live.events import MemoryEventBroker
from lecture_assistant.live.models import AudioChunk, RecordingSession
from lecture_assistant.live.spool import MAX_SEQ
from lecture_assistant.transcripts.models import TranscriptSegment
from tests.conftest import MakeUser, make_settings
from tests.courses_support import World
from tests.helpers import audit
from tests.live_support import SCRIPT, recording, wire

# Starlette prefers the `httpx2` package for its test client; plain httpx still works.
with warnings.catch_warnings():
    warnings.simplefilter("ignore", StarletteDeprecationWarning)
    from starlette.testclient import TestClient, WebSocketTestSession


@pytest.fixture
def ingest_settings(tmp_path: Path, settings: Settings) -> Settings:
    script = tmp_path / "script.json"
    script.write_text(json.dumps([vars(line) for line in SCRIPT]), encoding="utf-8")
    return make_settings(
        ingest_spool_dir=tmp_path / "spool",
        audio_store_dir=tmp_path / "audio",
        asr_replay_script=script,
    )


@pytest.fixture
def ingest(ingest_settings: Settings, db: AsyncSession) -> Iterator[TestClient]:
    app: FastAPI = create_ingest_app(ingest_settings, event_broker=MemoryEventBroker())
    app.state.ingest.tick_seconds = 0.05
    with TestClient(app) as test_client:
        yield test_client


def until(ws: WebSocketTestSession, kind: str) -> dict[str, Any]:
    while True:
        message: dict[str, Any] = ws.receive_json()
        if message["type"] == kind:
            return message


async def test_recording_over_the_websocket(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        assert ws.receive_json() == {"type": "hello_ack", "next_seq": 0, "status": "live"}
        ws.send_json({"type": "hello", "codec": "pcm16", "rate": 16000})
        for seq in range(25):
            ws.send_bytes(wire(seq))
        assert until(ws, "final")["text"] == SCRIPT[0].text
        ack = until(ws, "ack")
        while ack["seq"] < 24:
            ack = until(ws, "ack")
        ws.send_json({"type": "stop", "last_seq": 24})
        stopped = until(ws, "stopped")

    assert stopped == {"type": "stopped", "duration_ms": 2_500, "gaps": []}
    row = await db.get(RecordingSession, uuid.UUID(sid), populate_existing=True)
    assert row is not None
    assert row.status == "ended"
    texts = list(await db.scalars(select(TranscriptSegment.text).order_by(TranscriptSegment.seq)))
    assert texts[:2] == [SCRIPT[0].text, SCRIPT[1].text]
    assert len(texts) == 3  # the third sentence was cut by the stop
    assert (await db.scalar(select(AudioChunk.seq_to))) == 24
    assert len(await audit(db, "recording.stopped")) == 1


async def test_reconnect_with_a_new_ticket_resumes(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
        for seq in range(15):
            ws.send_bytes(wire(seq))
        ack = until(ws, "ack")
        while ack["seq"] < 14:
            ack = until(ws, "ack")
    # The network dropped. The phone gets a fresh ticket and resends from the ack.
    renewed = await client.post(
        f"/api/v1/recording-sessions/{sid}/ticket", headers=w.teacher.headers
    )
    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={renewed.json()['ticket']}") as ws:
        assert until(ws, "hello_ack")["next_seq"] == 15
        for seq in range(10, 30):
            ws.send_bytes(wire(seq))
        ws.send_json({"type": "stop", "last_seq": 29})
        stopped = until(ws, "stopped")

    assert stopped["gaps"] == []
    texts = list(await db.scalars(select(TranscriptSegment.text).order_by(TranscriptSegment.seq)))
    assert texts == [line.text for line in SCRIPT[:3]]


async def test_bad_or_spent_tickets_are_refused(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]
    url = f"/ws/v1/record/{sid}"

    for bad in (
        f"{url}?ticket=nope",
        url,
        f"/ws/v1/record/{uuid.uuid4()}?ticket={ticket['ticket']}",
    ):
        with ingest.websocket_connect(bad) as ws, pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401

    with ingest.websocket_connect(f"{url}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
    with ingest.websocket_connect(f"{url}?ticket={ticket['ticket']}") as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 4401  # single use


async def test_protocol_errors_close_the_socket(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
        ws.send_bytes(b"\x00\x00\x00\x01 too short")
        with pytest.raises(WebSocketDisconnect) as closed:
            until(ws, "never")
        assert closed.value.code == 4400


async def test_api_stop_closes_the_recorder(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
        for seq in range(12):
            ws.send_bytes(wire(seq))
        ack = until(ws, "ack")
        while ack["seq"] < 11:
            ack = until(ws, "ack")
        await client.post(f"/api/v1/recording-sessions/{sid}/stop", headers=w.teacher.headers)
        assert until(ws, "status")["status"] == "ended"
        stopped = until(ws, "stopped")

    assert stopped["duration_ms"] == 1_200
    assert (await db.scalar(select(AudioChunk.seq_to))) == 11


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "stop", "last_seq": MAX_SEQ},
        {"type": "stop", "last_seq": 10**15},
        {"type": "stop", "last_seq": -2},
        {"type": "stop", "last_seq": True},
        {"type": "stop"},
        {"type": "capture_gap", "from_ms": -1, "to_ms": 100},
        {"type": "capture_gap", "from_ms": 100, "to_ms": 100},
        {"type": "capture_gap", "from_ms": 0, "to_ms": MAX_SEQ * 100 + 1},
        {"type": "capture_gap", "from_ms": False, "to_ms": 100},
        {"type": "capture_gap", "from_ms": 0},
    ],
)
async def test_invalid_controls_cannot_allocate_unbounded_audio(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest: TestClient,
    payload: dict[str, Any],
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
        ws.send_json(payload)
        with pytest.raises(WebSocketDisconnect) as closed:
            until(ws, "never")
        assert closed.value.code == 4400

    assert await db.scalar(select(AudioChunk.id)) is None
    row = await db.get(RecordingSession, uuid.UUID(sid), populate_existing=True)
    assert row is not None
    assert row.status == "live"
    assert row.gaps == []


async def test_empty_recording_can_stop(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest: TestClient
) -> None:
    w = await World.build(client, make_user)
    _lecture, ticket = await recording(client, w)
    sid = ticket["session"]["id"]

    with ingest.websocket_connect(f"/ws/v1/record/{sid}?ticket={ticket['ticket']}") as ws:
        until(ws, "hello_ack")
        ws.send_json({"type": "stop", "last_seq": -1})
        assert until(ws, "stopped") == {"type": "stopped", "duration_ms": 0, "gaps": []}
