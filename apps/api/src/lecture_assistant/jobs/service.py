"""The processing-job queue: a Postgres table, claimed with SKIP LOCKED (ADR 0020).

Jobs are enqueued in the same transaction as the event that causes them, so a job is
never lost and never runs for something that was rolled back. The worker polls for due
jobs; a job whose worker died is reclaimed after `jobs_stale_seconds`.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.jobs.models import JobKind, JobStatus, ProcessingJob

logger = logging.getLogger(__name__)

RETRY_BASE_SECONDS = 30
DEFER_SECONDS = 60


class JobDeferred(Exception):  # noqa: N818 - a signal, not an error
    """The job cannot run yet (e.g. the lecture is still being recorded)."""


async def enqueue(
    db: AsyncSession,
    lecture_id: uuid.UUID,
    kind: JobKind,
    *,
    delay_seconds: float = 0,
    payload: dict[str, Any] | None = None,
) -> None:
    """Add a pending job unless one is already pending for this lecture and kind.
    With `payload`, a pending job gets those keys too.

    Does not commit: the caller's transaction decides."""
    statement = insert(ProcessingJob).values(
        lecture_id=lecture_id,
        kind=kind.value,
        run_after=now_utc() + timedelta(seconds=delay_seconds),
        payload=payload or {},
    )
    columns, pending = ["lecture_id", "kind"], text("status = 'pending'")
    if payload:
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=columns,
                index_where=pending,
                set_={"payload": ProcessingJob.payload.op("||")(statement.excluded.payload)},
            )
        )
    else:
        await db.execute(
            statement.on_conflict_do_nothing(index_elements=columns, index_where=pending)
        )


async def claim(db: AsyncSession, *, stale_seconds: int) -> ProcessingJob | None:
    """Take one due job and mark it running; commits. None when nothing is due.

    Due means pending and past `run_after`, or running for longer than `stale_seconds`
    (its worker died). A pending job waits while the same lecture's job of the same
    kind is still running, so one lecture is never processed twice at once."""
    now = now_utc()
    stale_before = now - timedelta(seconds=stale_seconds)
    other = aliased(ProcessingJob)
    busy = exists().where(
        other.lecture_id == ProcessingJob.lecture_id,
        other.kind == ProcessingJob.kind,
        other.id != ProcessingJob.id,
        other.status == JobStatus.RUNNING.value,
        other.started_at >= stale_before,
    )
    job = await db.scalar(
        select(ProcessingJob)
        .where(
            or_(
                and_(
                    ProcessingJob.status == JobStatus.PENDING.value,
                    ProcessingJob.run_after <= now,
                    ~busy,
                ),
                and_(
                    ProcessingJob.status == JobStatus.RUNNING.value,
                    ProcessingJob.started_at < stale_before,
                ),
            )
        )
        .order_by(ProcessingJob.run_after)
        .limit(1)
        .with_for_update(skip_locked=True, of=ProcessingJob)
    )
    if job is None:
        await db.commit()
        return None
    if job.status == JobStatus.RUNNING.value:
        logger.warning("job.reclaimed", extra={"job_id": str(job.id)})
    job.status = JobStatus.RUNNING.value
    job.attempts += 1
    job.started_at = now
    job.finished_at = None
    job.updated_at = now
    await db.commit()
    return job


async def succeed(db: AsyncSession, job_id: uuid.UUID) -> None:
    job = await db.get(ProcessingJob, job_id, with_for_update=True)
    if job is not None:
        now = now_utc()
        job.status = JobStatus.SUCCEEDED.value
        job.last_error = None
        job.finished_at = now
        job.updated_at = now
    await db.commit()


async def defer(db: AsyncSession, job_id: uuid.UUID, seconds: float = DEFER_SECONDS) -> None:
    """Put the job back without counting the attempt."""
    job = await db.get(ProcessingJob, job_id, with_for_update=True)
    if job is not None:
        await _requeue(db, job, now_utc() + timedelta(seconds=seconds), count_attempt=False)
    await db.commit()


async def fail(db: AsyncSession, job_id: uuid.UUID, error: str, *, max_attempts: int) -> None:
    """Record a failure: retry with backoff, or give up after `max_attempts`.

    `error` must not contain transcript text or personal data (it is shown to staff)."""
    job = await db.get(ProcessingJob, job_id, with_for_update=True)
    if job is not None:
        now = now_utc()
        job.last_error = error[:500]
        if job.attempts >= max_attempts:
            job.status = JobStatus.FAILED.value
            job.finished_at = now
            job.updated_at = now
        else:
            delay = RETRY_BASE_SECONDS * 2 ** (job.attempts - 1)
            await _requeue(db, job, now + timedelta(seconds=delay), count_attempt=True)
    await db.commit()


async def _requeue(
    db: AsyncSession, job: ProcessingJob, run_after: datetime, *, count_attempt: bool
) -> None:
    now = now_utc()
    pending = await db.scalar(
        select(ProcessingJob.id).where(
            ProcessingJob.lecture_id == job.lecture_id,
            ProcessingJob.kind == job.kind,
            ProcessingJob.status == JobStatus.PENDING.value,
            ProcessingJob.id != job.id,
        )
    )
    job.updated_at = now
    if pending is not None:
        # A newer request already waits and will redo the work; this one is done.
        job.status = JobStatus.SUCCEEDED.value
        job.finished_at = now
        job.last_error = None
        return
    job.status = JobStatus.PENDING.value
    job.run_after = run_after
    job.started_at = None
    if not count_attempt:
        job.attempts = max(job.attempts - 1, 0)


async def latest_job(
    db: AsyncSession, lecture_id: uuid.UUID, kind: JobKind
) -> ProcessingJob | None:
    return await db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.lecture_id == lecture_id, ProcessingJob.kind == kind.value)
        .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id)
        .limit(1)
    )
