"""`worker` process: arq background jobs.

Run with: arq lecture_assistant.entrypoints.worker.WorkerSettings
"""

import logging
from datetime import UTC, datetime
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from lecture_assistant.ai.factory import build_batch_asr, build_llm, build_translator
from lecture_assistant.analytics.rollup import rollup_recent
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.core.config import Settings, get_settings
from lecture_assistant.core.db import create_engine, create_sessionmaker
from lecture_assistant.core.logging import configure_logging
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.retention.service import apply_retention

logger = logging.getLogger(__name__)


async def ping(_ctx: dict[str, Any]) -> str:
    """Smoke-test job: proves the queue round trip works. arq needs at least one job."""
    return "pong"


async def ensure_analytics_partitions(ctx: dict[str, Any], months_ahead: int = 2) -> int:
    """Create monthly `analytics_events` partitions for this month and the next ones.

    Idempotent. Runs daily, so the next month's partition always exists in advance.
    Returns the number of months checked.
    """
    engine: AsyncEngine = ctx["engine"]
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "select public.ensure_analytics_partition("
                "(date_trunc('month', cast(:today as date)) + make_interval(months => m))::date)"
                " from generate_series(0, :ahead) as m"
            ),
            {"today": datetime.now(UTC).date(), "ahead": months_ahead},
        )
    logger.info("analytics.partitions_ensured", extra={"months": months_ahead + 1})
    return months_ahead + 1


async def rollup_analytics(ctx: dict[str, Any]) -> int:
    """Rebuild today's and yesterday's analytics rollups (ADR 0028). Idempotent."""
    deps: JobDeps = ctx["job_deps"]
    return await rollup_recent(deps.sessionmaker, get_settings().analytics_timezone)


async def apply_retention_rules(ctx: dict[str, Any]) -> int:
    """Delete audio and raw analytics past their retention period (ADR 0029)."""
    deps: JobDeps = ctx["job_deps"]
    result = await apply_retention(deps.sessionmaker, deps.store, now_utc())
    return result.recordings + result.events + result.sessions


async def run_processing_jobs(ctx: dict[str, Any]) -> int:
    """Run due rows of `processing_jobs` (ADR 0020). Polled by cron; arq's `unique`
    cron flag keeps one poll at a time per worker."""
    deps: JobDeps = ctx["job_deps"]
    return await run_due(deps)


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging("worker", settings.log_level)
    ctx["engine"] = create_engine(settings)
    ctx["job_deps"] = JobDeps(
        sessionmaker=create_sessionmaker(ctx["engine"]),
        store=LocalAudioStore(settings.audio_store_dir),
        batch_asr=build_batch_asr(settings),
        stale_seconds=settings.jobs_stale_seconds,
        max_attempts=settings.jobs_max_attempts,
        translator=build_translator(settings),
        sentence_max_ms=settings.sentence_max_ms,
        llm=build_llm(settings),
        yield_to_live=settings.jobs_yield_to_live,
    )
    logger.info("worker.started")


async def shutdown(ctx: dict[str, Any]) -> None:
    deps: JobDeps | None = ctx.get("job_deps")
    if deps is not None:
        await deps.translator.aclose()
        await deps.llm.aclose()
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


def _poll_cron(settings: Settings) -> Any:
    """A cron entry firing every `jobs_poll_seconds` (rounded to fit a minute or hour)."""
    poll = settings.jobs_poll_seconds
    timeout = settings.jobs_stale_seconds
    if poll < 60:
        return cron(run_processing_jobs, second=set(range(0, 60, poll)), timeout=timeout)
    return cron(
        run_processing_jobs,
        second={0},
        minute=set(range(0, 60, max(poll // 60, 1))),
        timeout=timeout,
    )


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        ping,
        ensure_analytics_partitions,
        run_processing_jobs,
        rollup_analytics,
        apply_retention_rules,
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron(ensure_analytics_partitions, hour={3}, minute={17}, run_at_startup=True),
        # Hourly, so the dashboard is at most an hour behind; the 00:07 run closes the day.
        cron(rollup_analytics, minute={7}, run_at_startup=True),
        cron(apply_retention_rules, hour={4}, minute={27}),
        _poll_cron(get_settings()),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
