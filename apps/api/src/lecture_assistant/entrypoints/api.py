"""`api` process: REST under /api/v1 and SSE streams.

Run with: uvicorn lecture_assistant.entrypoints.api:create_app --factory
"""

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from lecture_assistant.admin.router import router as admin_router
from lecture_assistant.analytics.router import router as analytics_router
from lecture_assistant.auth.provider import AuthProvider, GoTrueAuthProvider
from lecture_assistant.auth.router import router as auth_router
from lecture_assistant.auth.service import RoleCache
from lecture_assistant.auth.tokens import TokenVerifier, http_jwks_loader
from lecture_assistant.core.app import build_app
from lecture_assistant.core.config import Settings, get_settings
from lecture_assistant.core.ratelimit import RateLimiter, RedisRateLimiter
from lecture_assistant.courses.router import router as courses_router
from lecture_assistant.lectures.router import router as lectures_router
from lecture_assistant.live.events import EventBroker, RedisEventBroker
from lecture_assistant.live.router import router as live_router
from lecture_assistant.live.sse import router as live_sse_router
from lecture_assistant.materials.router import router as materials_router
from lecture_assistant.privacy.router import router as privacy_router
from lecture_assistant.retention.router import router as retention_router
from lecture_assistant.slides.router import router as slides_router
from lecture_assistant.transcripts.router import router as transcripts_router
from lecture_assistant.uploads.router import router as uploads_router


def create_app(
    settings: Settings | None = None,
    *,
    auth_provider: AuthProvider | None = None,
    token_verifier: TokenVerifier | None = None,
    rate_limiter: RateLimiter | None = None,
    event_broker: EventBroker | None = None,
) -> FastAPI:
    """Build the api process. Tests inject fakes for Supabase Auth and Redis."""
    settings = settings or get_settings()
    app = build_app(settings, service="api", title="Lecture Assistant API")

    if auth_provider is None or token_verifier is None:
        http = httpx.AsyncClient()
        app.state.closers.append(http.aclose)
        auth_provider = auth_provider or GoTrueAuthProvider(
            settings.supabase_url,
            settings.supabase_anon_key.get_secret_value(),
            settings.supabase_service_role_key.get_secret_value(),
            http,
        )
        token_verifier = token_verifier or TokenVerifier(
            http_jwks_loader(settings.auth_jwks_url, http),
            issuer=settings.auth_issuer,
            audience=settings.auth_jwt_audience,
        )
    if rate_limiter is None:
        redis = Redis.from_url(settings.redis_url)
        app.state.closers.append(redis.aclose)
        rate_limiter = RedisRateLimiter(redis)

    if event_broker is None:
        events_redis = Redis.from_url(
            settings.redis_url, socket_connect_timeout=1, socket_timeout=3
        )
        app.state.closers.append(events_redis.aclose)
        event_broker = RedisEventBroker(
            events_redis,
            maxlen=settings.live_stream_maxlen,
            ttl_seconds=settings.live_stream_ttl_seconds,
        )

    app.state.auth_provider = auth_provider
    app.state.token_verifier = token_verifier
    app.state.rate_limiter = rate_limiter
    app.state.role_cache = RoleCache(settings.roles_cache_seconds)
    app.state.event_broker = event_broker

    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(analytics_router)
    app.include_router(courses_router)
    app.include_router(lectures_router)
    app.include_router(live_router)
    app.include_router(live_sse_router)
    app.include_router(transcripts_router)
    app.include_router(materials_router)
    app.include_router(retention_router)
    app.include_router(privacy_router)
    app.include_router(uploads_router)
    app.include_router(slides_router)
    return app
