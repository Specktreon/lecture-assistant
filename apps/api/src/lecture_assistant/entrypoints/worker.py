"""`worker` process: arq background jobs.

Run with: arq lecture_assistant.entrypoints.worker.WorkerSettings
"""

import logging
from typing import Any, ClassVar

from arq.connections import RedisSettings

from lecture_assistant.core.config import get_settings
from lecture_assistant.core.logging import configure_logging

logger = logging.getLogger(__name__)


async def ping(_ctx: dict[str, Any]) -> str:
    """Smoke-test job: proves the queue round trip works. arq needs at least one job."""
    return "pong"


async def startup(_ctx: dict[str, Any]) -> None:
    configure_logging("worker", get_settings().log_level)
    logger.info("worker.started")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [ping]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    health_check_interval = 30
