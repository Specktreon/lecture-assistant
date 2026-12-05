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

from lecture_assistant.core.config import get_settings
from lecture_assistant.core.db import create_engine
from lecture_assistant.core.logging import configure_logging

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


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging("worker", settings.log_level)
    ctx["engine"] = create_engine(settings)
    logger.info("worker.started")


async def shutdown(ctx: dict[str, Any]) -> None:
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping, ensure_analytics_partitions]
    cron_jobs: ClassVar[list[Any]] = [
        cron(ensure_analytics_partitions, hour={3}, minute={17}, run_at_startup=True)
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
