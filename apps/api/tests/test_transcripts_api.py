"""Transcript review, correction, publication and audio (Milestone G, ADR 0021/0023)."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator
from lecture_assistant.core.config import Settings
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment
from lecture_assistant.transcripts.service import sign_audio, verify_audio
from tests.conftest import MakeUser, make_settings
from tests.courses_support import World
from tests.helpers import audit, events
from tests.jobs_support import recorded_lecture
from tests.live_support import SCRIPT, recording

SECRET = "test-salt-0123456789"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(audio_store_dir=tmp_path / "audio")


@pytest.fixture
def ingest_deps(app: FastAPI, tmp_path: Path, settings: Settings) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(settings.audio_store_dir),
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
    )


@pytest.fixture
def job_deps(app: FastAPI, settings: Settings) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=LocalAudioStore(settings.audio_store_dir),
        batch_asr=ReplayBatchASR(SCRIPT),
        stale_seconds=600,
        max_attempts=2,
        translator=FakeTranslator(),
    )


async def processed(
    client: httpx.AsyncClient, make_user: MakeUser, ingest_deps: IngestDeps, job_deps: JobDeps
) -> tuple[World, str]:
    """A lecture whose recording ended and whose final transcript was built."""
    w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps)
    assert await run_due(job_deps) == 2
    return w, str(lecture_id)


async def view(
    client: httpx.AsyncClient, headers: dict[str, str], lecture_id: str, **params: Any
) -> httpx.Response:
    return await client.get(
        f"/api/v1/lectures/{lecture_id}/transcript", headers=headers, params=params
    )


async def correct(  # noqa: PLR0917 - mirrors the URL and body fields
    client: httpx.AsyncClient,
    headers: dict[str, str],
    lecture_id: str,
    seq: int,
    transcript_id: str,
    text: str,
) -> httpx.Response:
    return await client.patch(
        f"/api/v1/lectures/{lecture_id}/transcript/segments/{seq}",
        json={"transcript_id": transcript_id, "text": text},
        headers=headers,
    )


async def test_staff_review_view_has_final_words_status_and_audio(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)

    response = await view(client, w.teacher.headers, lecture_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["transcript"]["kind"] == "final"
    assert body["can_edit"] is True
    assert body["published_at"] is None
    assert [s["text"] for s in body["segments"]] == [line.text for line in SCRIPT]
    assert body["segments"][0]["words"][0]["start_ms"] == 0
    assert body["processing"]["status"] == "succeeded"
    (audio,) = body["recordings"]
    assert audio["duration_ms"] == 32_000

    played = await client.get(audio["url"])
    assert played.status_code == 200
    assert played.headers["content-type"] == "audio/wav"
    assert played.content[:4] == b"RIFF"
    partial = await client.get(audio["url"], headers={"Range": "bytes=44-107"})
    assert partial.status_code == 206
    assert len(partial.content) == 64
    assert partial.headers["content-range"].startswith("bytes 44-107/")


async def test_view_pages_through_lines(
    client: httpx.AsyncClient, make_user: MakeUser, ingest_deps: IngestDeps, job_deps: JobDeps
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)

    first = (await view(client, w.teacher.headers, lecture_id, limit=5)).json()
    rest = (await view(client, w.teacher.headers, lecture_id, after_seq=4, limit=100)).json()

    assert [s["seq"] for s in first["segments"]] == [0, 1, 2, 3, 4]
    assert first["has_more"] is True
    assert rest["segments"][0]["seq"] == 5
    assert rest["has_more"] is False


async def test_students_see_only_a_published_transcript(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)

    hidden = await view(client, w.student.headers, lecture_id)
    assert hidden.status_code == 404
    assert hidden.json()["type"].endswith("transcript-not-published")
    assert (await view(client, w.outsider.headers, lecture_id)).status_code == 404

    published = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/publish", headers=w.teacher.headers
    )
    assert published.status_code == 200
    assert published.json()["published_at"] is not None
    (entry,) = await audit(db, "transcript.published")
    assert entry.actor_id == w.teacher.id

    body = (await view(client, w.student.headers, lecture_id)).json()
    assert body["can_edit"] is False
    assert len(body["segments"]) == len(SCRIPT)
    assert all(s["words"] == [] for s in body["segments"])
    assert body["processing"] is None
    assert body["recordings"] == []
    assert (await view(client, w.outsider.headers, lecture_id)).status_code == 404

    # Publishing twice changes nothing; unpublishing hides it again.
    again = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/publish", headers=w.teacher.headers
    )
    assert again.json()["published_at"] == published.json()["published_at"]
    assert len(await audit(db, "transcript.published")) == 1
    hide = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/unpublish", headers=w.teacher.headers
    )
    assert hide.json() == {"published_at": None}
    assert len(await audit(db, "transcript.unpublished")) == 1
    assert (await view(client, w.student.headers, lecture_id)).status_code == 404


async def test_publishing_needs_lines(client: httpx.AsyncClient, make_user: MakeUser) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)

    response = await client.post(
        f"/api/v1/lectures/{lecture['id']}/transcript/publish", headers=w.teacher.headers
    )

    assert response.status_code == 409
    assert response.json()["type"].endswith("transcript-empty")


async def test_first_correction_copies_the_final_version(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)
    final_id = (await view(client, w.teacher.headers, lecture_id)).json()["transcript"]["id"]

    response = await correct(client, w.teacher.headers, lecture_id, 2, final_id, "  Phrase 3. ")

    assert response.status_code == 200, response.text
    body = response.json()
    corrected_id = body["transcript"]["id"]
    assert corrected_id != final_id
    assert (body["transcript"]["kind"], body["transcript"]["version"]) == ("corrected", 1)
    assert body["segment"] == {
        **body["segment"],
        "seq": 2,
        "text": "Phrase 3.",
        "words": [],
    }
    versions = {
        t.id: t
        for t in await db.scalars(select(Transcript).execution_options(populate_existing=True))
    }
    corrected = versions[uuid.UUID(corrected_id)]
    assert corrected.based_on_id == uuid.UUID(final_id)
    assert corrected.is_current
    assert not versions[uuid.UUID(final_id)].is_current
    # The final version keeps the recognised text; the copy has every line.
    final_line = await db.scalar(
        select(TranscriptSegment.text).where(
            TranscriptSegment.transcript_id == uuid.UUID(final_id), TranscriptSegment.seq == 2
        )
    )
    assert final_line == SCRIPT[2].text
    page = (await view(client, w.teacher.headers, lecture_id)).json()
    assert page["transcript"]["id"] == corrected_id
    assert [s["text"] for s in page["segments"]] == [
        "Phrase 3." if i == 2 else line.text for i, line in enumerate(SCRIPT)
    ]
    (entry,) = await audit(db, "transcript.segment_corrected")
    assert entry.before == {"transcript_id": corrected_id, "seq": 2, "text": SCRIPT[2].text}
    assert entry.after == {"transcript_id": corrected_id, "seq": 2, "text": "Phrase 3."}
    (event,) = await events(db, "transcript.segment_corrected")
    assert event.properties == {}

    # The old id is stale now; the new one edits the same copy.
    stale = await correct(client, w.teacher.headers, lecture_id, 3, final_id, "X")
    assert stale.status_code == 409
    assert stale.json()["type"].endswith("transcript-changed")
    second = await correct(client, w.teacher.headers, lecture_id, 3, corrected_id, "Phrase 4.")
    assert second.json()["transcript"]["id"] == corrected_id
    # Saving the same text again writes nothing.
    await correct(client, w.teacher.headers, lecture_id, 3, corrected_id, "Phrase 4.")
    assert len(await audit(db, "transcript.segment_corrected")) == 2


async def test_correction_rules(
    client: httpx.AsyncClient, make_user: MakeUser, ingest_deps: IngestDeps, job_deps: JobDeps
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)
    final_id = (await view(client, w.teacher.headers, lecture_id)).json()["transcript"]["id"]

    missing = await correct(client, w.teacher.headers, lecture_id, 999, final_id, "X")
    empty = await correct(client, w.teacher.headers, lecture_id, 0, final_id, "   ")
    student = await correct(client, w.student.headers, lecture_id, 0, final_id, "X")
    other = await correct(client, w.other_teacher.headers, lecture_id, 0, final_id, "X")

    assert missing.status_code == 404
    assert empty.status_code == 422
    assert student.status_code == 403
    assert other.status_code == 404


async def test_reprocess(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    w, lecture_id = await processed(client, make_user, ingest_deps, job_deps)

    response = await client.post(
        f"/api/v1/lectures/{lecture_id}/transcript/reprocess", headers=w.teacher.headers
    )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "pending"
    assert len(await audit(db, "transcript.reprocess_requested")) == 1
    assert await run_due(job_deps) == 2
    body = (await view(client, w.teacher.headers, lecture_id)).json()
    assert (body["transcript"]["kind"], body["transcript"]["version"]) == ("final", 2)

    other = await World.build(client, make_user)
    lecture, _ticket = await recording(client, other)
    busy = await client.post(
        f"/api/v1/lectures/{lecture['id']}/transcript/reprocess", headers=other.teacher.headers
    )
    assert busy.status_code == 409
    assert busy.json()["type"].endswith("nothing-to-process")


def test_audio_tokens_expire_and_cannot_be_forged() -> None:
    recording_id = uuid.uuid4()
    now = datetime.now(UTC)
    path, expires_at = sign_audio(SECRET, recording_id, 60, now)
    token = path.rsplit("/", 1)[1]

    assert verify_audio(SECRET, token, now) == recording_id
    assert verify_audio(SECRET, token, now + timedelta(seconds=61)) is None
    assert verify_audio("another-secret-123", token, now) is None
    raw_id, expires, signature = token.split(".")
    assert verify_audio(SECRET, f"{uuid.uuid4().hex}.{expires}.{signature}", now) is None
    assert verify_audio(SECRET, f"{raw_id}.{int(expires) + 999}.{signature}", now) is None
    assert verify_audio(SECRET, "garbage", now) is None
    assert expires_at <= now + timedelta(seconds=60)


async def test_audio_rejects_bad_tokens(client: httpx.AsyncClient, db: AsyncSession) -> None:
    path, _ = sign_audio(SECRET, uuid.uuid4(), 60)  # valid signature, unknown recording
    assert (await client.get(path)).status_code == 404
    assert (await client.get("/api/v1/audio/nope")).status_code == 404
