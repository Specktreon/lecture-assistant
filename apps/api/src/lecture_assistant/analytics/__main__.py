"""Rebuild analytics rollups now: `python -m lecture_assistant.analytics [--days N]`.

For operators (backfill after a change in metric definitions) and the end-to-end
tests. The worker does the same every hour for today and yesterday (ADR 0028).
"""

import argparse
import asyncio
import logging

from lecture_assistant.analytics.rollup import rollup_recent
from lecture_assistant.core.config import get_settings
from lecture_assistant.core.db import create_engine, create_sessionmaker
from lecture_assistant.core.logging import configure_logging

logger = logging.getLogger(__name__)


async def main(days: int) -> int:
    settings = get_settings()
    configure_logging("analytics", settings.log_level)
    engine = create_engine(settings)
    try:
        return await rollup_recent(
            create_sessionmaker(engine), settings.analytics_timezone, days=days
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=2, help="today and the days before it")
    asyncio.run(main(max(1, parser.parse_args().days)))
