"""Run due processing jobs once and exit: `python -m lecture_assistant.jobs`.

For operators (process a lecture now, without waiting for the worker's poll) and for
the end-to-end tests. Uses the same settings as the worker.
"""

import asyncio
import logging

from lecture_assistant.ai.factory import build_batch_asr, build_llm, build_translator
from lecture_assistant.core.config import get_settings
from lecture_assistant.core.db import create_engine, create_sessionmaker
from lecture_assistant.core.logging import configure_logging
from lecture_assistant.jobs.runner import JobDeps, run_due
from lecture_assistant.live.storage import LocalAudioStore

logger = logging.getLogger(__name__)


async def main() -> int:
    settings = get_settings()
    configure_logging("jobs", settings.log_level)
    engine = create_engine(settings)
    try:
        deps = JobDeps(
            sessionmaker=create_sessionmaker(engine),
            store=LocalAudioStore(settings.audio_store_dir),
            batch_asr=build_batch_asr(settings),
            stale_seconds=settings.jobs_stale_seconds,
            max_attempts=settings.jobs_max_attempts,
            translator=build_translator(settings),
            sentence_max_ms=settings.sentence_max_ms,
            llm=build_llm(settings),
        )
        try:
            count = await run_due(deps, limit=1000)
        finally:
            await deps.translator.aclose()
            await deps.llm.aclose()
    finally:
        await engine.dispose()
    logger.info("jobs.ran", extra={"count": count})
    return count


if __name__ == "__main__":
    asyncio.run(main())
