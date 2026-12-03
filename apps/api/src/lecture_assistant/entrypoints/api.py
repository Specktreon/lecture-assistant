"""`api` process: REST under /api/v1 and SSE streams.

Run with: uvicorn lecture_assistant.entrypoints.api:create_app --factory
"""

from fastapi import FastAPI

from lecture_assistant.core.app import build_app
from lecture_assistant.core.config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    return build_app(settings or get_settings(), service="api", title="Lecture Assistant API")
