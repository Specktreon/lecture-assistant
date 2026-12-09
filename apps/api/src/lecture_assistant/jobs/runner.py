"""Runs due processing jobs in the worker (ADR 0020)."""

import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Every model, so foreign keys to tables no job module imports (e.g. users) resolve in
# the worker and the jobs CLI, which never load the API routers.
import lecture_assistant.models  # noqa: F401
from lecture_assistant.ai.batch import BatchASR
from lecture_assistant.ai.llm import FakeLLM, LLMClient
from lecture_assistant.ai.translate import Translator
from lecture_assistant.core.logging import job_id_var, lecture_id_var
from lecture_assistant.jobs import service
from lecture_assistant.jobs.final_transcript import run_final_transcript
from lecture_assistant.jobs.models import JobKind, ProcessingJob
from lecture_assistant.live.storage import AudioStore
from lecture_assistant.materials.generate import generate_materials
from lecture_assistant.transcripts.translation import translate_transcript

logger = logging.getLogger(__name__)


@dataclass
class JobDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    store: AudioStore
    batch_asr: BatchASR
    stale_seconds: int
    max_attempts: int
    translator: Translator
    sentence_max_ms: int = 8000
    llm: LLMClient = field(default_factory=FakeLLM)


async def _dispatch(deps: JobDeps, job: ProcessingJob) -> None:
    if job.kind == JobKind.TRANSLATE_TRANSCRIPT.value:
        translated = await translate_transcript(
            deps.sessionmaker, deps.translator, job.lecture_id, max_ms=deps.sentence_max_ms
        )
        logger.info(
            "job.succeeded",
            extra={"translated": translated.translated, "removed": translated.removed},
        )
        return
    if job.kind == JobKind.GENERATE_MATERIALS.value:
        generated = await generate_materials(
            deps.sessionmaker, deps.llm, job.lecture_id, force=bool(job.payload.get("force"))
        )
        logger.info(
            "job.succeeded",
            extra={
                "skipped": generated.skipped,
                "sections": generated.sections,
                "blocks": generated.blocks,
                "cards": generated.cards,
                "flagged": generated.flagged,
            },
        )
        return
    if job.kind != JobKind.FINAL_TRANSCRIPT.value:
        raise ValueError("unknown-kind")
    result = await run_final_transcript(
        deps.sessionmaker, deps.store, deps.batch_asr, job.lecture_id
    )
    logger.info(
        "job.succeeded", extra={"segments": result.segments, "recordings": result.recordings}
    )


async def run_one(deps: JobDeps) -> ProcessingJob | None:
    """Claim and run one due job. Returns the job, or None when nothing was due."""
    async with deps.sessionmaker() as db:
        job = await service.claim(db, stale_seconds=deps.stale_seconds)
    if job is None:
        return None
    job_token = job_id_var.set(str(job.id))
    lecture_token = lecture_id_var.set(str(job.lecture_id))
    try:
        logger.info("job.started", extra={"kind": job.kind, "attempt": job.attempts})
        try:
            await _dispatch(deps, job)
        except service.JobDeferred:
            async with deps.sessionmaker() as db:
                await service.defer(db, job.id)
            logger.info("job.deferred")
            return job
        except Exception as exc:
            logger.exception("job.failed")
            async with deps.sessionmaker() as db:
                await service.fail(db, job.id, type(exc).__name__, max_attempts=deps.max_attempts)
            return job
        async with deps.sessionmaker() as db:
            await service.succeed(db, job.id)
        return job
    finally:
        job_id_var.reset(job_token)
        lecture_id_var.reset(lecture_token)


async def run_due(deps: JobDeps, limit: int = 10) -> int:
    """Run due jobs one after another, up to `limit`. Returns how many ran."""
    count = 0
    while count < limit and await run_one(deps) is not None:
        count += 1
    return count
