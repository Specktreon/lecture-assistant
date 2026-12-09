"""`ingest` process: the recorder WebSocket, audio archive and live recognition.

Run with: uvicorn lecture_assistant.entrypoints.ingest:create_app --factory
"""

import asyncio
import logging

from fastapi import FastAPI
from redis.asyncio import Redis

from lecture_assistant.ai.factory import build_streaming_asr, build_translator
from lecture_assistant.core.app import build_app
from lecture_assistant.core.config import Settings, get_settings
from lecture_assistant.live.events import EventBroker, RedisEventBroker
from lecture_assistant.live.ingest import IngestDeps
from lecture_assistant.live.recorder_ws import IngestRegistry
from lecture_assistant.live.recorder_ws import router as recorder_router
from lecture_assistant.live.storage import LocalAudioStore

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None, *, event_broker: EventBroker | None = None
) -> FastAPI:
    settings = settings or get_settings()
    app = build_app(settings, service="ingest", title="Lecture Assistant Ingest")
    asr = build_streaming_asr(settings)
    translator = build_translator(settings)
    app.state.closers.append(translator.aclose)
    if event_broker is None:
        redis = Redis.from_url(
            settings.redis_url, socket_connect_timeout=settings.live_publish_timeout_seconds
        )
        app.state.closers.append(redis.aclose)
        event_broker = RedisEventBroker(
            redis, maxlen=settings.live_stream_maxlen, ttl_seconds=settings.live_stream_ttl_seconds
        )
    registry = IngestRegistry(
        IngestDeps(
            sessionmaker=app.state.sessionmaker,
            store=LocalAudioStore(settings.audio_store_dir),
            asr=asr,
            spool_dir=settings.ingest_spool_dir,
            events=event_broker,
            publish_timeout_seconds=settings.live_publish_timeout_seconds,
            translator=translator,
            sentence_max_ms=settings.sentence_max_ms,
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
