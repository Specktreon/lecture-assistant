"""`ingest` process: the recorder WebSocket, audio archive and live recognition.

Run with: uvicorn lecture_assistant.entrypoints.ingest:create_app --factory
"""

import asyncio
import logging

from fastapi import FastAPI

from lecture_assistant.ai.factory import build_streaming_asr
from lecture_assistant.core.app import build_app
from lecture_assistant.core.config import Settings, get_settings
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.recorder_ws import IngestRegistry
from lecture_assistant.live.recorder_ws import router as recorder_router
from lecture_assistant.live.storage import LocalAudioStore

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = build_app(settings, service="ingest", title="Lecture Assistant Ingest")
    asr = build_streaming_asr(settings)
    registry = IngestRegistry(
        IngestDeps(
            sessionmaker=app.state.sessionmaker,
            store=LocalAudioStore(settings.audio_store_dir),
            asr=asr,
            spool_dir=settings.ingest_spool_dir,
        )
    )
    app.state.ingest = registry
    app.include_router(recorder_router)

    async def start() -> None:
        await registry.recover()
        warm_up = getattr(asr, "warm_up", None)
        if warm_up is not None:  # load Whisper before the first lecture, off the event loop
            app.state.warm_up = asyncio.create_task(asyncio.to_thread(warm_up))

    app.state.starters.append(start)
    app.state.closers.append(registry.close)
    return app
