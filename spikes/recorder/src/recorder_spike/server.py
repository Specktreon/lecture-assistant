"""Tiny recorder server: serves the phone page and receives audio over a WebSocket.

Protocol (JSON text messages unless noted):
  phone -> server  {"type": "hello", "codec": "pcm16", "rate": 16000, "device": {...}}
  server -> phone  {"type": "hello_ack", "next_seq": n}   resend everything from n
  phone -> server  binary audio frame (see session.py)
  server -> phone  {"type": "ack", "seq": n}   every second: frames 0..n are safe
  phone -> server  {"type": "event", "name": ..., "at": iso, "detail": {...}}
  phone -> server  {"type": "stop"}
  server -> phone  {"type": "stopped", ...summary}   safe to close

Output: out/<session_id>/audio.wav and gaps.json.
Run: uv run recorder-spike   (then expose it over HTTPS, see README)
"""

import asyncio
import contextlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from recorder_spike.session import FrameError, Session, parse_frame

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
SESSION_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
ACK_INTERVAL_S = 1.0

logger = logging.getLogger("recorder_spike")


def create_app(out_dir: Path) -> FastAPI:
    app = FastAPI(title="Recorder spike", docs_url=None, redoc_url=None)
    sessions: dict[str, Session] = {}

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.websocket("/ws/record/{session_id}")
    async def record(websocket: WebSocket, session_id: str) -> None:
        if not SESSION_ID.match(session_id):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        session = sessions.get(session_id)
        if session is None:
            session = Session(session_id, out_dir / session_id)
            sessions[session_id] = session
        session.connections += 1
        session.add_event({"name": "server_connected", "detail": {"n": session.connections}})
        logger.info("session %s connected (#%d)", session_id, session.connections)

        last_acked = -2

        async def send_acks() -> None:
            nonlocal last_acked
            while True:
                await asyncio.sleep(ACK_INTERVAL_S)
                seq = session.highest_contiguous
                if seq != last_acked:
                    await websocket.send_json({"type": "ack", "seq": seq})
                    last_acked = seq

        ack_task = asyncio.create_task(send_acks())
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    try:
                        seq, pcm = parse_frame(message["bytes"])
                    except FrameError as exc:
                        session.add_event({"name": "bad_frame", "detail": {"error": str(exc)}})
                        continue
                    session.add_frame(seq, pcm)
                elif message.get("text") is not None and await _handle_text(
                    websocket, session, json.loads(message["text"])
                ):
                    break
        except WebSocketDisconnect:
            pass
        finally:
            ack_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await ack_task
            if not session.stopped:
                session.add_event({"name": "server_disconnected"})
            logger.info("session %s disconnected", session_id)

    return app


async def _handle_text(websocket: WebSocket, session: Session, msg: dict[str, Any]) -> bool:
    """Handle one control message. Returns True when the session is finished."""
    kind = msg.get("type")
    if kind == "hello":
        session.add_event(
            {"name": "hello", "detail": {k: v for k, v in msg.items() if k != "type"}}
        )
        await websocket.send_json({"type": "hello_ack", "next_seq": session.highest_contiguous + 1})
    elif kind == "event":
        session.add_event(
            {"name": msg.get("name"), "at": msg.get("at"), "detail": msg.get("detail", {})}
        )
    elif kind == "stop":
        summary = session.finalize()
        await websocket.send_json({"type": "stopped", **summary})
        await websocket.close()
        return True
    return False


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    out_dir = Path(os.environ.get("RECORDER_OUT_DIR", "out")).resolve()
    port = int(os.environ.get("RECORDER_PORT", "8765"))
    logger.info("writing recordings to %s", out_dir)
    uvicorn.run(create_app(out_dir), host="127.0.0.1", port=port)
