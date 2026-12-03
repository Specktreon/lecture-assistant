"""`ingest` process: recorder WebSocket and ASR streams (Phase 3).

Milestone A ships only the liveness endpoint so the process runs in `make dev`.
Run with: uvicorn lecture_assistant.entrypoints.ingest:create_app --factory
"""

from fastapi import FastAPI

from lecture_assistant.core.app import build_app
from lecture_assistant.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    return build_app(settings or get_settings(), service="ingest", title="Lecture Assistant Ingest")
