"""The recorder WebSocket of the `ingest` process (ADR 0016).

`/ws/v1/record/{session_id}?ticket=...` — the ticket comes from the API and works once.

Client to server:
- binary: 4-byte big-endian frame number, then 100 ms of 16 kHz mono PCM16 (3200 bytes);
- `{"type": "hello", "codec": "pcm16", "rate": 16000}`;
- `{"type": "capture_gap", "from_ms": ..., "to_ms": ...}` when the phone lost audio;
- `{"type": "stop", "last_seq": n}`.

Server to client: `hello_ack {next_seq, status}`, `ack {seq}` every second (every frame up
to `seq` is stored), `status {status}`, `partial`, `final`, `warning {code}`,
`stopped {duration_ms, gaps}`. Close codes: 4401 bad ticket, 4409 replaced by a newer
connection, 4410 recording ended, 4400 protocol error.
"""

import asyncio
import contextlib
import json
import logging
import struct
import uuid
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from lecture_assistant.ai.asr import FRAME_BYTES, FRAME_MS
from lecture_assistant.core.logging import lecture_id_var
from lecture_assistant.live.ingest import IngestDeps, IngestSession
from lecture_assistant.live.models import RecordingStatus
from lecture_assistant.live.service import redeem_ticket
from lecture_assistant.live.spool import MAX_SEQ

logger = logging.getLogger(__name__)

router = APIRouter()

CLOSE_BAD_TICKET = 4401
CLOSE_REPLACED = 4409
CLOSE_ENDED = 4410
CLOSE_PROTOCOL = 4400
STOP_WAIT_SECONDS = 10.0  # at stop, how long to wait for frames still being resent
TICK_SECONDS = 1.0
HEADER = struct.Struct(">I")


class IngestRegistry:
    """The recordings this ingest process is handling, one runtime per session."""

    def __init__(self, deps: IngestDeps, tick_seconds: float = TICK_SECONDS) -> None:
        self.deps = deps
        self.tick_seconds = tick_seconds
        self.sessions: dict[uuid.UUID, IngestSession] = {}
        self.sockets: dict[uuid.UUID, WebSocket] = {}
        self._supervisors: dict[uuid.UUID, asyncio.Task[None]] = {}
        self._lock = asyncio.Lock()

    async def get(self, session_id: uuid.UUID) -> IngestSession | None:
        async with self._lock:
            runtime = self.sessions.get(session_id)
            if runtime is not None and runtime.finished:
                # Its stop is still draining ASR/archiving. A second runtime would
                # race the same spool and could destroy it underneath that stop.
                return None
            if runtime is None:
                runtime = await IngestSession.load(session_id, self.deps)
                if runtime is None:
                    return None
                self._start(runtime)
            return runtime

    def _start(self, runtime: IngestSession) -> None:
        self.sessions[runtime.session_id] = runtime
        self._supervisors[runtime.session_id] = asyncio.create_task(self._supervise(runtime))

    async def _supervise(self, runtime: IngestSession) -> None:
        """Every second: save progress, ack, and end the recording if the API stopped it."""
        while not runtime.finished:
            try:
                status = await runtime.tick()
            except Exception:
                logger.exception("ingest.tick_failed")
                status = runtime.status
            if status == RecordingStatus.ENDED.value and not runtime.finished:
                stopped = await runtime.finish(None, via_recorder=False)
                await runtime._notify(stopped)
                socket = self.sockets.get(runtime.session_id)
                if socket is not None:
                    with contextlib.suppress(Exception):
                        await socket.close(code=1000)
                break
            await runtime._notify({"type": "ack", "seq": runtime.spool.contiguous})
            await asyncio.sleep(self.tick_seconds)
        if runtime._finish_task is not None:
            await asyncio.shield(runtime._finish_task)
        if self.sessions.get(runtime.session_id) is runtime:
            self.sessions.pop(runtime.session_id, None)
            self._supervisors.pop(runtime.session_id, None)

    async def recover(self) -> None:
        """At startup: pick up recordings left in the spool by a previous process."""
        if not self.deps.spool_dir.is_dir():
            return
        for entry in sorted(self.deps.spool_dir.iterdir()):
            try:
                session_id = uuid.UUID(entry.name)
            except ValueError:
                continue
            try:
                runtime = await IngestSession.load(session_id, self.deps, allow_ended=True)
                if runtime is None:
                    continue
                if runtime.status == RecordingStatus.ENDED.value:
                    await runtime.finish(None, via_recorder=False)
                else:
                    await runtime.source_connected(False)
                    self._start(runtime)
            except Exception:
                logger.exception("ingest.recover_failed")

    async def close(self) -> None:
        for task in list(self._supervisors.values()):
            task.cancel()
        for runtime in list(self.sessions.values()):
            await runtime.close()
        self.sessions.clear()


def _int(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _sender(websocket: WebSocket) -> Any:
    lock = asyncio.Lock()

    async def send(message: dict[str, Any]) -> None:
        async with lock:
            await websocket.send_json(message)

    return send


async def _on_frame(websocket: WebSocket, runtime: IngestSession, data: bytes) -> bool:
    if len(data) != HEADER.size + FRAME_BYTES:
        await websocket.close(code=CLOSE_PROTOCOL)
        return False
    (seq,) = HEADER.unpack_from(data)
    try:
        await runtime.add_frame(seq, data[HEADER.size :])
    except ValueError:
        await websocket.close(code=CLOSE_PROTOCOL)
        return False
    return True


async def _on_text(websocket: WebSocket, runtime: IngestSession, text: str | None) -> bool:
    try:
        payload = json.loads(text or "")
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        await websocket.close(code=CLOSE_PROTOCOL)
        return False
    kind = payload.get("type")
    if kind == "capture_gap":
        from_ms, to_ms = _int(payload, "from_ms"), _int(payload, "to_ms")
        if from_ms is None or to_ms is None or not 0 <= from_ms < to_ms <= MAX_SEQ * FRAME_MS:
            await websocket.close(code=CLOSE_PROTOCOL)
            return False
        runtime.record_capture_gap(from_ms, to_ms)
    elif kind == "stop":
        last_seq = _int(payload, "last_seq")
        if last_seq is None or not -1 <= last_seq < MAX_SEQ:
            await websocket.close(code=CLOSE_PROTOCOL)
            return False
        await runtime.wait_for_frames(last_seq, STOP_WAIT_SECONDS)
        stopped = await runtime.finish(last_seq, via_recorder=True)
        if runtime.send is not None:
            await runtime.send(stopped)
        await websocket.close(code=1000)
        return False
    # "hello" and unknown messages need no answer.
    return True


async def _attach(websocket: WebSocket, session_id: uuid.UUID) -> IngestSession | None:
    """Check the ticket and connect this socket to the recording's runtime."""
    registry: IngestRegistry = websocket.app.state.ingest
    async with registry.deps.sessionmaker() as db:
        session = (
            await redeem_ticket(db, session_id, ticket)
            if (ticket := websocket.query_params.get("ticket"))
            else None
        )
    if session is None:
        await websocket.close(code=CLOSE_BAD_TICKET)
        return None
    lecture_id_var.set(str(session.lecture_id))
    runtime = await registry.get(session_id)
    if runtime is None:
        await websocket.close(code=CLOSE_ENDED)
        return None
    previous = registry.sockets.get(session_id)
    registry.sockets[session_id] = websocket
    if previous is not None:
        with contextlib.suppress(Exception):
            await previous.close(code=CLOSE_REPLACED)
    runtime.send = _sender(websocket)
    await runtime.source_connected(True)
    await runtime.send(
        {"type": "hello_ack", "next_seq": runtime.spool.contiguous + 1, "status": runtime.status}
    )
    return runtime


@router.websocket("/ws/v1/record/{session_id}")
async def record(websocket: WebSocket, session_id: uuid.UUID) -> None:
    await websocket.accept()
    runtime = await _attach(websocket, session_id)
    if runtime is None:
        return
    registry: IngestRegistry = websocket.app.state.ingest
    try:
        keep_going = True
        while keep_going:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break
            if (data := message.get("bytes")) is not None:
                keep_going = await _on_frame(websocket, runtime, data)
            else:
                keep_going = await _on_text(websocket, runtime, message.get("text"))
    except (WebSocketDisconnect, RuntimeError):
        pass  # the phone went away; the runtime keeps going until it comes back or stops
    finally:
        if registry.sockets.get(session_id) is websocket:
            registry.sockets.pop(session_id, None)
            runtime.send = None
            if not runtime.finished:
                await runtime.source_connected(False)
