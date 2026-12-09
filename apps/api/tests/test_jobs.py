"""The processing-job queue and the final-transcript job (ADRs 0020-0022)."""

import uuid
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.ai.asr import FRAME_BYTES
from lecture_assistant.ai.replay import ReplayASR, ReplayBatchASR
from lecture_assistant.ai.translate import FakeTranslator
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.jobs import service
from lecture_assistant.jobs.models import JobKind, JobStatus, ProcessingJob
from lecture_assistant.jobs.runner import JobDeps, run_due, run_one
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.models import AudioChunk, Recording
from lecture_assistant.live.storage import WAV_HEADER_BYTES, LocalAudioStore
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment
from tests.conftest import MakeUser
from tests.courses_support import World
from tests.jobs_support import BrokenBatchASR, recorded_lecture
from tests.live_support import SCRIPT, frame, recording


@pytest.fixture
def store(tmp_path: Path) -> LocalAudioStore:
    return LocalAudioStore(tmp_path / "audio")


@pytest.fixture
def ingest_deps(app: FastAPI, tmp_path: Path, store: LocalAudioStore) -> IngestDeps:
    return IngestDeps(
        sessionmaker=app.state.sessionmaker,
        store=store,
        asr=ReplayASR(SCRIPT),
        spool_dir=tmp_path / "spool",
        drain_seconds=5,
    )


@pytest.fixture
def batch() -> ReplayBatchASR:
    return ReplayBatchASR(SCRIPT)


@pytest.fixture
def job_deps(app: FastAPI, store: LocalAudioStore, batch: ReplayBatchASR) -> JobDeps:
    return JobDeps(
        sessionmaker=app.state.sessionmaker,
        store=store,
        batch_asr=batch,
        stale_seconds=600,
        max_attempts=2,
        translator=FakeTranslator(),
    )


async def jobs(db: AsyncSession) -> list[ProcessingJob]:
    query = select(ProcessingJob).order_by(ProcessingJob.created_at)
    return list(await db.scalars(query.execution_options(populate_existing=True)))


async def versions(db: AsyncSession, lecture_id: uuid.UUID) -> list[Transcript]:
    query = (
        select(Transcript)
        .where(Transcript.lecture_id == lecture_id)
        .order_by(Transcript.created_at)
        .execution_options(populate_existing=True)
    )
    return list(await db.scalars(query))


async def make_due(db: AsyncSession) -> None:
    await db.execute(update(ProcessingJob).values(run_after=now_utc() - timedelta(seconds=1)))
    await db.commit()


async def test_stopping_a_recording_builds_the_final_transcript(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    *,
    batch: ReplayBatchASR,
    store: LocalAudioStore,
) -> None:
    _w, lecture_id, session_id = await recorded_lecture(client, make_user, ingest_deps)
    (job,) = await jobs(db)
    assert (job.kind, job.status, job.lecture_id) == ("final_transcript", "pending", lecture_id)
    live_before = [
        (s.seq, s.text)
        for s in await db.scalars(select(TranscriptSegment).order_by(TranscriptSegment.seq))
    ]

    assert await run_due(job_deps) == 3  # the final transcript, then its translations and materials

    job, translate, generate = await jobs(db)
    assert (job.status, job.attempts, job.last_error) == ("succeeded", 1, None)
    assert (translate.kind, translate.status) == ("translate_transcript", "succeeded")
    assert (generate.kind, generate.status) == ("generate_materials", "succeeded")
    rec = await db.scalar(select(Recording).where(Recording.recording_session_id == session_id))
    assert rec is not None
    assert (rec.duration_ms, rec.size_bytes) == (32_000, WAV_HEADER_BYTES + 320 * FRAME_BYTES)
    master = store.local_path(rec.storage_path).read_bytes()
    assert master[WAV_HEADER_BYTES:] == b"".join(
        frame(seq, level=seq % 30000 + 1) for seq in range(320)
    )
    assert master[:4] == b"RIFF"
    assert batch.calls == [(store.local_path(rec.storage_path), "fr", 32_000)]

    live, final = await versions(db, lecture_id)
    assert (live.kind, live.is_current) == ("live", False)
    assert (final.kind, final.version, final.is_current, final.model) == (
        "final",
        1,
        True,
        "replay-batch",
    )
    rows = list(
        await db.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.transcript_id == final.id)
            .order_by(TranscriptSegment.seq)
        )
    )
    assert [r.text for r in rows] == [line.text for line in SCRIPT]
    assert all(r.recording_session_id == session_id for r in rows)
    assert rows[0].words is not None
    assert rows[0].words[0]["start_ms"] == 0
    # The live version is untouched.
    live_after = [
        (s.seq, s.text)
        for s in await db.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.transcript_id == live.id)
            .order_by(TranscriptSegment.seq)
        )
    ]
    assert live_after == live_before

    # Reprocessing makes version 2 and reuses the assembled audio.
    await service.enqueue(db, lecture_id, JobKind.FINAL_TRANSCRIPT)
    await db.commit()
    assert await run_due(job_deps) == 3
    _live, old, new = await versions(db, lecture_id)
    assert (old.is_current, new.version, new.is_current) == (False, 2, True)
    assert len(list(await db.scalars(select(Recording)))) == 1


async def test_enqueue_joins_a_pending_job(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, ingest_deps: IngestDeps
) -> None:
    _w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps, 10)
    await service.enqueue(db, lecture_id, JobKind.FINAL_TRANSCRIPT)
    await service.enqueue(db, lecture_id, JobKind.FINAL_TRANSCRIPT)
    await db.commit()
    assert len(await jobs(db)) == 1


async def test_job_waits_while_the_lecture_is_still_recording(
    client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser, job_deps: JobDeps
) -> None:
    w = await World.build(client, make_user)
    lecture, _ticket = await recording(client, w)
    await service.enqueue(db, uuid.UUID(lecture["id"]), JobKind.FINAL_TRANSCRIPT)
    await db.commit()

    assert await run_one(job_deps) is not None
    (job,) = await jobs(db)
    assert (job.status, job.attempts) == ("pending", 0)
    assert job.run_after > now_utc()
    assert await run_one(job_deps) is None  # not due again yet


async def test_failures_retry_then_stop(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    _w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps, 10)
    job_deps.batch_asr = BrokenBatchASR()

    await run_one(job_deps)
    (job,) = await jobs(db)
    assert (job.status, job.attempts, job.last_error) == ("pending", 1, "RuntimeError")
    assert job.run_after > now_utc()

    await make_due(db)
    await run_one(job_deps)
    (job,) = await jobs(db)
    assert (job.status, job.attempts) == ("failed", 2)
    assert job.finished_at is not None
    assert [v.kind for v in await versions(db, lecture_id)] == ["live"]


async def test_stale_running_job_is_reclaimed(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    await recorded_lecture(client, make_user, ingest_deps, 10)
    await db.execute(
        update(ProcessingJob).values(
            status=JobStatus.RUNNING.value,
            attempts=1,
            started_at=now_utc() - timedelta(hours=1),
        )
    )
    await db.commit()

    job = await run_one(job_deps)
    assert job is not None
    row, _translate, _generate = await jobs(db)
    assert (row.status, row.attempts) == ("succeeded", 2)


async def test_fresh_running_job_blocks_a_second_run_of_the_same_lecture(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    _w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps, 10)
    await db.execute(
        update(ProcessingJob).values(status=JobStatus.RUNNING.value, started_at=now_utc())
    )
    await service.enqueue(db, lecture_id, JobKind.FINAL_TRANSCRIPT)
    await db.commit()
    await make_due(db)

    assert await run_one(job_deps) is None


async def test_teacher_corrections_stay_current(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
) -> None:
    _w, lecture_id, _session = await recorded_lecture(client, make_user, ingest_deps, 10)
    await db.execute(update(Transcript).values(is_current=False))
    await db.flush()
    db.add(Transcript(lecture_id=lecture_id, kind="corrected", version=1, is_current=True))
    await db.commit()

    await run_due(job_deps)

    current = [v.kind for v in await versions(db, lecture_id) if v.is_current]
    assert current == ["corrected"]
    assert "final" in [v.kind for v in await versions(db, lecture_id)]


async def test_a_missing_chunk_becomes_silence(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    ingest_deps: IngestDeps,
    job_deps: JobDeps,
    *,
    store: LocalAudioStore,
) -> None:
    await recorded_lecture(client, make_user, ingest_deps)
    await db.execute(delete(AudioChunk).where(AudioChunk.seq_from == 0))
    await db.commit()

    await run_due(job_deps)

    rec = await db.scalar(select(Recording))
    assert rec is not None
    assert rec.duration_ms == 32_000
    pcm = store.local_path(rec.storage_path).read_bytes()[WAV_HEADER_BYTES:]
    assert pcm[: 300 * FRAME_BYTES] == bytes(300 * FRAME_BYTES)
    assert pcm[300 * FRAME_BYTES :] == b"".join(
        frame(seq, level=seq % 30000 + 1) for seq in range(300, 320)
    )
