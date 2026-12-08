"""Read an ASGI stream incrementally: httpx.ASGITransport buffers until it ends."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import FastAPI
from starlette.types import Message, Scope


@dataclass(frozen=True)
class SseMessage:
    event: str
    data: dict[str, Any]
    id: str | None = None


class SseResponse:
    def __init__(self, app: FastAPI, path: str, headers: dict[str, str]) -> None:
        self.status = 0
        self.headers: dict[str, str] = {}
        self.messages: asyncio.Queue[SseMessage] = asyncio.Queue()
        self.started = asyncio.Event()
        self.body = ""
        self._pending = ""
        self._receive: asyncio.Queue[Message] = asyncio.Queue()
        self._receive.put_nowait({"type": "http.request", "body": b"", "more_body": False})
        path, _, query = path.partition("?")
        scope: Scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode(),
            "root_path": "",
            "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        self.task = asyncio.create_task(app(scope, self._receive.get, self._send))

    async def _send(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.headers = {key.decode(): value.decode() for key, value in message["headers"]}
            self.started.set()
        elif message["type"] == "http.response.body":
            text = message.get("body", b"").decode()
            self.body += text
            self._pending += text
            if self.headers.get("content-type", "").startswith("text/event-stream"):
                while "\n\n" in self._pending:
                    frame, self._pending = self._pending.split("\n\n", 1)
                    fields = dict(line.split(":", 1) for line in frame.splitlines() if ":" in line)
                    if "data" in fields:
                        self.messages.put_nowait(
                            SseMessage(
                                event=fields.get("event", "message").strip(),
                                data=json.loads(fields["data"]),
                                id=fields["id"].strip() if "id" in fields else None,
                            )
                        )

    async def next(self) -> SseMessage:
        return await asyncio.wait_for(self.messages.get(), timeout=3)

    async def close(self) -> None:
        self._receive.put_nowait({"type": "http.disconnect"})
        if not self.task.done():
            self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)


@asynccontextmanager
async def sse_response(
    app: FastAPI, path: str, headers: dict[str, str]
) -> AsyncIterator[SseResponse]:
    response = SseResponse(app, path, headers)
    try:
        await asyncio.wait_for(response.started.wait(), timeout=3)
        yield response
    finally:
        await response.close()


async def stream_status(app: FastAPI, path: str, headers: dict[str, str]) -> httpx.Response:
    async with sse_response(app, path, headers) as response:
        return httpx.Response(response.status, headers=response.headers)
