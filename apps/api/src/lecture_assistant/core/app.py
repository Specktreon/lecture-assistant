"""FastAPI application factory shared by the `api` and `ingest` processes."""

from importlib.metadata import version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lecture_assistant.core.config import Environment, Settings
from lecture_assistant.core.errors import register_error_handlers
from lecture_assistant.core.health import router as health_router
from lecture_assistant.core.logging import configure_logging
from lecture_assistant.core.middleware import REQUEST_ID_HEADER, RequestContextMiddleware


def build_app(settings: Settings, *, service: str, title: str) -> FastAPI:
    configure_logging(service, settings.log_level)

    is_production = settings.app_env is Environment.PRODUCTION
    app = FastAPI(
        title=title,
        version=version("lecture-assistant"),
        docs_url=None if is_production else "/docs",
        redoc_url=None,
        openapi_url=None if is_production else "/openapi.json",
    )
    app.state.settings = settings
    app.state.service_name = service

    register_error_handlers(app)
    app.include_router(health_router)

    # Middleware order: the last one added runs first. CORS must see every response,
    # including the 500s produced by RequestContextMiddleware.
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # auth uses bearer tokens in a header, never cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
        max_age=600,
    )
    return app
