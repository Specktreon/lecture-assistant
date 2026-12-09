"""Apply the retention rules now: `python -m lecture_assistant.retention`.

The worker runs the same every night (ADR 0029); this is for operators and tests.
"""

import asyncio
import logging

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.core.config import get_settings
from lecture_assistant.core.db import create_engine, create_sessionmaker
from lecture_assistant.core.logging import configure_logging
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.retention.service import apply_retention

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    configure_logging("retention", settings.log_level)
    engine = create_engine(settings)
    try:
        await apply_retention(
            create_sessionmaker(engine), LocalAudioStore(settings.audio_store_dir), now_utc()
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
