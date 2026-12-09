"""Uploading an existing recording and lecture slides (Milestone L, ADR 0030)."""

import struct
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.asr import FRAME_BYTES
from lecture_assistant.ai.llm import FakeLLM
from lecture_assistant.ai.replay import ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.core.config import Settings
from lecture_assistant.jobs.models import JobKind, ProcessingJob
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.live.models import AudioChunk, RecordingSession
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.materials.generate import Generator
from lecture_assistant.slides.service import (
    InvalidSlidesError,
    read_pages,
    relevant_pages,
    slide_context,
    vocabulary_prompt,
)
from lecture_assistant.uploads.router import CHUNK_BYTES
from tests.conftest import MakeUser, make_settings
from tests.courses_support import World, create_lecture
from tests.live_support import SCRIPT


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(audio_store_dir=tmp_path / "audio")


@pytest.fixture
def batch() -> ReplayBatchASR:
    return ReplayBatchASR(SCRIPT)


@pytest.fixture
def job_deps(app: FastAPI, settings: Settings, batch: ReplayBatchASR) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(settings.audio_store_dir),
        batch_asr=batch,
        stale_seconds=600,
        max_attempts=2,
        translator=FakeTranslator(),
        llm=FakeLLM(),
    )


def pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]
    kids = []
    for text in pages:
        number = len(objects) + 1
        stream = f"BT /F1 18 Tf 50 700 Td ({text}) Tj ET".encode()
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {number + 1} 0 R "
            "/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 "
            "/BaseFont /Helvetica >> >> >> >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(f"{number} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % index + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


SLIDES = pdf(
    "Constraint programming: domains and propagation",
    "Arc consistency removes unsupported values",
    "Backtracking search with heuristics",
)


def pcm(seconds: float) -> bytes:
    samples = int(seconds * 16000)
    return struct.pack(f"<{samples}h", *([1200, -1200] * (samples // 2 + 1))[:samples])


def base(lecture_id: str) -> str:
    return f"/api/v1/lectures/{lecture_id}"


async def start_upload(client: httpx.AsyncClient, w: World, lecture_id: str) -> dict[str, Any]:
    response = await client.post(
        f"{base(lecture_id)}/uploads", json={"consent_confirmed": True}, headers=w.teacher.headers
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def put_chunk(  # noqa: PLR0917
    client: httpx.AsyncClient, w: World, lecture_id: str, session: str, index: int, body: bytes
) -> httpx.Response:
    return await client.put(
        f"{base(lecture_id)}/uploads/{session}/chunks/{index}",
        content=body,
        headers={**w.teacher.headers, "content-type": "application/octet-stream"},
    )


async def setup(client: httpx.AsyncClient, make_user: MakeUser) -> tuple[World, str]:
    w = await World.build(client, make_user)
    lecture = await create_lecture(client, w.teacher, w.course_id, days=-1)
    return w, lecture["id"]


# --- Recording upload -------------------------------------------------------------------


async def test_uploaded_recording_becomes_a_transcript(  # noqa: PLR0917
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    job_deps: JobDeps,
    batch: ReplayBatchASR,
    settings: Settings,
) -> None:
    w, lecture_id = await setup(client, make_user)
    upload = await start_upload(client, w, lecture_id)
    assert (upload["chunk_seconds"], upload["received"]) == (30, [])
    session = upload["session_id"]
    audio = pcm(30) + pcm(4.05)
    assert len(audio) > CHUNK_BYTES
    for index in (1, 0):  # order does not matter
        part = audio[index * CHUNK_BYTES : (index + 1) * CHUNK_BYTES]
        assert (await put_chunk(client, w, lecture_id, session, index, part)).status_code == 204

    # Resuming returns the same session and what it already has.
    again = await start_upload(client, w, lecture_id)
    assert (again["session_id"], again["received"]) == (session, [0, 1])
    # An upload in progress is not a live lecture and starts no transcript job.
    assert (await client.get(f"{base(lecture_id)}/live/state", headers=w.student.headers)).json()[
        "session"
    ] is None
    assert await run_due(job_deps) == 0

    done = await client.post(
        f"{base(lecture_id)}/uploads/{session}/complete",
        json={"chunks": 2},
        headers=w.teacher.headers,
    )
    assert done.status_code == 200, done.text
    row = await db.get(RecordingSession, uuid.UUID(session))
    assert row is not None
    assert (row.status, row.asr_provider, row.duration_ms) == ("ended", "upload", 34_100)
    chunks = list(
        await db.scalars(
            select(AudioChunk).where(AudioChunk.session_id == row.id).order_by(AudioChunk.seq_from)
        )
    )
    assert [(c.seq_from, c.seq_to) for c in chunks] == [(0, 299), (300, 340)]
    assert (await db.scalars(select(AuditLog.action))).all().count("recording.uploaded") == 1

    assert await run_due(job_deps) >= 1
    path, language, duration = batch.calls[0]
    assert (language, duration) == ("fr", 34_100)
    assert path.is_relative_to(settings.audio_store_dir)
    transcript = await client.get(f"{base(lecture_id)}/transcript", headers=w.teacher.headers)
    assert transcript.status_code == 200
    assert transcript.json()["segments"]
    # Finished uploads cannot be touched again.
    late = await put_chunk(client, w, lecture_id, session, 2, pcm(1))
    assert late.status_code == 404


async def test_completing_needs_every_piece(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    w, lecture_id = await setup(client, make_user)
    session = (await start_upload(client, w, lecture_id))["session_id"]
    await put_chunk(client, w, lecture_id, session, 0, pcm(30))
    await put_chunk(client, w, lecture_id, session, 2, pcm(5))
    url = f"{base(lecture_id)}/uploads/{session}/complete"
    gap = await client.post(url, json={"chunks": 3}, headers=w.teacher.headers)
    assert gap.status_code == 409
    assert gap.json()["type"].endswith("upload-incomplete")
    # A short piece in the middle is refused too: every piece but the last is 30 s.
    await put_chunk(client, w, lecture_id, session, 1, pcm(10))
    short = await client.post(url, json={"chunks": 3}, headers=w.teacher.headers)
    assert short.status_code == 409


@pytest.mark.parametrize("body", [b"", b"\x01", bytes(CHUNK_BYTES + 2)])
async def test_bad_pieces_are_refused(
    client: httpx.AsyncClient, make_user: MakeUser, body: bytes
) -> None:
    w, lecture_id = await setup(client, make_user)
    session = (await start_upload(client, w, lecture_id))["session_id"]
    response = await put_chunk(client, w, lecture_id, session, 0, body)
    assert response.status_code in (413, 422)


async def test_upload_needs_consent_and_staff(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    w, lecture_id = await setup(client, make_user)
    url = f"{base(lecture_id)}/uploads"
    no_consent = await client.post(
        url, json={"consent_confirmed": False}, headers=w.teacher.headers
    )
    assert no_consent.status_code == 422
    student = await client.post(url, json={"consent_confirmed": True}, headers=w.student.headers)
    assert student.status_code == 403
    outsider = await client.post(url, json={"consent_confirmed": True}, headers=w.outsider.headers)
    assert outsider.status_code == 404


async def test_cancel_deletes_the_pieces(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, settings: Settings
) -> None:
    w, lecture_id = await setup(client, make_user)
    session = (await start_upload(client, w, lecture_id))["session_id"]
    await put_chunk(client, w, lecture_id, session, 0, pcm(3))
    folder = settings.audio_store_dir / lecture_id / session
    assert folder.is_dir()
    response = await client.delete(
        f"{base(lecture_id)}/uploads/{session}", headers=w.teacher.headers
    )
    assert response.status_code == 204
    assert await db.get(RecordingSession, uuid.UUID(session)) is None
    assert not folder.exists()
    fresh = await start_upload(client, w, lecture_id)
    assert fresh["session_id"] != session


async def test_no_upload_while_recording_live(
    client: httpx.AsyncClient, make_user: MakeUser
) -> None:
    w, lecture_id = await setup(client, make_user)
    live = await client.post(
        f"{base(lecture_id)}/recording-sessions",
        json={"consent_confirmed": True},
        headers=w.teacher.headers,
    )
    assert live.status_code == 201, live.text
    response = await client.post(
        f"{base(lecture_id)}/uploads", json={"consent_confirmed": True}, headers=w.teacher.headers
    )
    assert response.status_code == 409


# --- Slides ------------------------------------------------------------------------------


async def put_slides(
    client: httpx.AsyncClient, w: World, lecture_id: str, data: bytes
) -> httpx.Response:
    return await client.put(
        f"{base(lecture_id)}/slides",
        content=data,
        headers={**w.teacher.headers, "content-type": "application/pdf"},
    )


async def test_slides_upload_replace_download_delete(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, settings: Settings
) -> None:
    w, lecture_id = await setup(client, make_user)
    first = await put_slides(client, w, lecture_id, pdf("One"))
    assert first.status_code == 200, first.text
    response = await put_slides(client, w, lecture_id, SLIDES)
    assert response.status_code == 200
    body = response.json()
    assert (body["page_count"], body["pages_with_text"]) == (3, 3)
    # The replaced file is gone; only the new one is stored.
    stored = list((settings.audio_store_dir / lecture_id / "slides").iterdir())
    assert len(stored) == 1

    download = await client.get(f"{base(lecture_id)}/slides/file", headers=w.teacher.headers)
    assert (download.status_code, download.content) == (200, SLIDES)
    assert download.headers["content-type"] == "application/pdf"

    actions = (await db.scalars(select(AuditLog.action))).all()
    assert actions.count("slides.uploaded") == 2

    deleted = await client.delete(f"{base(lecture_id)}/slides", headers=w.teacher.headers)
    assert deleted.status_code == 204
    assert not list((settings.audio_store_dir / lecture_id / "slides").iterdir())
    gone = await client.get(f"{base(lecture_id)}/slides", headers=w.teacher.headers)
    assert gone.status_code == 404


async def test_students_get_slides_with_published_materials(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w, lecture_id = await setup(client, make_user)
    await put_slides(client, w, lecture_id, SLIDES)
    url = f"{base(lecture_id)}/slides/file"
    assert (await client.get(url, headers=w.student.headers)).status_code == 404
    assert (await client.get(url, headers=w.outsider.headers)).status_code == 404
    refused = await client.put(
        f"{base(lecture_id)}/slides",
        content=SLIDES,
        headers={**w.student.headers, "content-type": "application/pdf"},
    )
    assert refused.status_code == 403

    from lecture_assistant.analytics.service import now_utc  # noqa: PLC0415
    from lecture_assistant.lectures.models import Lecture  # noqa: PLC0415

    lecture = await db.get(Lecture, uuid.UUID(lecture_id))
    assert lecture is not None
    lecture.materials_published_at = now_utc()
    await db.commit()
    allowed = await client.get(url, headers=w.student.headers)
    assert (allowed.status_code, allowed.content) == (200, SLIDES)


@pytest.mark.parametrize("data", [b"hello", b"%PDF-1.4\nbroken", b"PK\x03\x04zip"])
async def test_unreadable_slides_are_refused(
    client: httpx.AsyncClient, make_user: MakeUser, data: bytes
) -> None:
    w, lecture_id = await setup(client, make_user)
    response = await put_slides(client, w, lecture_id, data)
    assert response.status_code == 422
    assert response.json()["type"].endswith("invalid-slides")


# --- Slides as AI context -----------------------------------------------------------------


def test_read_pages_extracts_text() -> None:
    pages = read_pages(SLIDES)
    assert pages[1] == "Arc consistency removes unsupported values"
    with pytest.raises(InvalidSlidesError):
        read_pages(b"not a pdf")


def test_vocabulary_prompt_and_relevant_pages() -> None:
    pages = read_pages(SLIDES)
    prompt = vocabulary_prompt(pages)
    assert prompt is not None
    assert "Arc consistency" in prompt
    assert "propagation" in prompt
    assert len(prompt) <= 600
    assert vocabulary_prompt(["", ""]) is None
    assert relevant_pages(pages, "we now use backtracking search with good heuristics") == [3]
    assert relevant_pages(pages, "nothing related here at all") == []
    assert slide_context(pages, [3]) == "[Slide 3] Backtracking search with heuristics"


async def test_whisper_gets_the_slide_vocabulary(
    client: httpx.AsyncClient, make_user: MakeUser, job_deps: JobDeps, batch: ReplayBatchASR
) -> None:
    w, lecture_id = await setup(client, make_user)
    await put_slides(client, w, lecture_id, SLIDES)
    session = (await start_upload(client, w, lecture_id))["session_id"]
    await put_chunk(client, w, lecture_id, session, 0, pcm(8))
    await client.post(
        f"{base(lecture_id)}/uploads/{session}/complete",
        json={"chunks": 1},
        headers=w.teacher.headers,
    )
    await run_due(job_deps)
    assert batch.prompts
    assert batch.prompts[0] is not None
    assert "Arc consistency" in batch.prompts[0]


class RecordingLLM(FakeLLM):
    def __init__(self) -> None:
        super().__init__()
        self.prompts: list[str] = []

    async def complete_json(self, task: Any, *, system: str, user: str, schema: Any) -> Any:
        self.prompts.append(user)
        return await super().complete_json(task, system=system, user=user, schema=schema)


async def test_material_prompts_include_matching_slides() -> None:
    from lecture_assistant.materials.generate import Line  # noqa: PLC0415

    llm = RecordingLLM()
    generator = Generator(llm, "en", read_pages(SLIDES))
    lines = [
        Line(1, 0, "Today we look at arc consistency."),
        Line(2, 4000, "Arc consistency removes values without support."),
    ]
    await generator.run(lines)
    outline, section = llm.prompts[0], llm.prompts[1]
    assert "Slide titles:" in outline
    assert "[Slide 2] Arc consistency removes unsupported values" in section
    # Citations still point at transcript lines only.
    assert "[S0001" in section


async def test_frames_are_padded_to_whole_frames(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    w, lecture_id = await setup(client, make_user)
    session = (await start_upload(client, w, lecture_id))["session_id"]
    response = await put_chunk(client, w, lecture_id, session, 0, bytes(FRAME_BYTES + 2))
    assert response.status_code == 204
    chunk = await db.scalar(select(AudioChunk).where(AudioChunk.session_id == uuid.UUID(session)))
    assert chunk is not None
    assert (chunk.seq_from, chunk.seq_to) == (0, 1)
    jobs = (await db.scalars(select(ProcessingJob.kind))).all()
    assert JobKind.FINAL_TRANSCRIPT.value not in jobs
