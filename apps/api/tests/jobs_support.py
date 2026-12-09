"""Shared setup for job and transcript tests: lectures with a finished recording."""

import uuid
from pathlib import Path

import httpx

from lecture_assistant.ai.batch import BatchSegment
from lecture_assistant.live.ingest import IngestDeps, IngestSession
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.live_support import frame, recording


class BrokenBatchASR:
    name = "broken"
    model = "broken"

    async def transcribe(
        self, audio: Path, *, language: str, duration_ms: int, prompt: str | None = None
    ) -> list[BatchSegment]:
        raise RuntimeError("model crashed")


async def recorded_lecture(
    client: httpx.AsyncClient, make_user: MakeUser, deps: IngestDeps, frames: int = 320
) -> tuple[World, uuid.UUID, uuid.UUID]:
    """A lecture with one finished recording of `frames` frames: (world, lecture, session)."""
    w = await World.build(client, make_user)
    lecture, ticket = await recording(client, w)
    runtime = await IngestSession.load(uuid.UUID(ticket["session"]["id"]), deps)
    assert runtime is not None
    for seq in range(frames):
        await runtime.add_frame(seq, frame(seq, level=seq % 30000 + 1))
    await runtime.finish(frames - 1, via_recorder=True)
    return w, uuid.UUID(lecture["id"]), runtime.session_id
