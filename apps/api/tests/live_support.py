"""Shared setup for recording and ingest tests."""

import struct
from typing import Any

import httpx

from lecture_assistant.ai.asr import FRAME_BYTES
from lecture_assistant.ai.replay import ScriptLine
from tests.conftest import AppUser
from tests.courses_support import World, create_lecture

# One sentence per second of audio, 100 ms of silence between them.
SCRIPT = [
    ScriptLine(i * 1000, i * 1000 + 900, f"Phrase numéro {i + 1} du cours.") for i in range(20)
]


async def start(
    client: httpx.AsyncClient, teacher: AppUser, lecture_id: str, **body: Any
) -> httpx.Response:
    return await client.post(
        f"/api/v1/lectures/{lecture_id}/recording-sessions",
        json={"consent_confirmed": True, **body},
        headers=teacher.headers,
    )


async def recording(client: httpx.AsyncClient, w: World) -> tuple[dict[str, Any], dict[str, Any]]:
    """A lecture with an open recording: (lecture, ticket response)."""
    lecture = await create_lecture(client, w.teacher, w.course_id, days=0)
    response = await start(client, w.teacher, lecture["id"])
    assert response.status_code == 201, response.text
    return lecture, dict(response.json())


def frame(seq: int, level: int = 1000) -> bytes:
    """Frame `seq` of a recording: a constant sample value, so frames are tellable apart."""
    return struct.pack("<h", level) * (FRAME_BYTES // 2)


def wire(seq: int, pcm: bytes | None = None) -> bytes:
    return struct.pack(">I", seq) + (pcm if pcm is not None else frame(seq))
