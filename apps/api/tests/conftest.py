import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

# Modules that read settings at import time (the arq worker) need these before import.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("SUPABASE_URL", "http://supabase.test")
os.environ.setdefault("SUPABASE_ANON_KEY", "test-anon-key")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-key")
os.environ.setdefault("HASH_SALT", "test-salt-0123456789")

from lecture_assistant.auth.models import Role, User, UserRole, UserStatus
from lecture_assistant.core.config import Environment, Settings
from lecture_assistant.core.ratelimit import MemoryRateLimiter
from lecture_assistant.entrypoints.api import create_app
from lecture_assistant.live.events import MemoryEventBroker
from tests.fakes import FakeAuthProvider, KeyPair, StaticJwks, make_verifier

API_DIR = Path(__file__).resolve().parents[1]
# A dedicated, disposable database: the test run drops and recreates `public`.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

TABLES = (
    "flashcard_reviews, flashcards, material_versions, materials, generation_runs, "
    "audit_log, analytics_events, daily_metrics, user_sessions, user_roles, invitations, "
    "system_settings, "
    "processing_jobs, recordings, translation_units, transcript_segments, transcripts, "
    "audio_chunks, lecture_slides, "
    "recording_sessions, "
    "lectures, course_enrollments, course_teachers, courses, users, institutions"
)


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "app_env": Environment.TEST,
        "database_url": TEST_DATABASE_URL or "postgresql+asyncpg://test:test@localhost:5432/test",
        "redis_url": "redis://localhost:6379/15",
        "cors_origins": "http://localhost:3000",
        "supabase_url": "http://supabase.test",
        "supabase_anon_key": "test-anon-key",
        "supabase_service_role_key": "test-service-key",
        "hash_salt": "test-salt-0123456789",
        "roles_cache_seconds": 0,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def keys() -> KeyPair:
    return KeyPair()


@pytest.fixture
def auth(keys: KeyPair) -> FakeAuthProvider:
    return FakeAuthProvider(keys)


@pytest.fixture
async def app(settings: Settings, keys: KeyPair, auth: FakeAuthProvider) -> AsyncIterator[FastAPI]:
    application = create_app(
        settings,
        auth_provider=auth,
        token_verifier=make_verifier(StaticJwks(keys)),
        rate_limiter=MemoryRateLimiter(),
        event_broker=MemoryEventBroker(),
    )
    yield application
    await application.state.engine.dispose()


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# --- Database ------------------------------------------------------------------------


def _reset_schema_and_migrate(url: str) -> None:
    async def reset() -> None:
        engine = create_async_engine(url)
        async with engine.begin() as conn:
            await conn.execute(text("drop schema if exists public cascade"))
            await conn.execute(text("create schema public"))
        await engine.dispose()

    asyncio.run(reset())
    config = Config(str(API_DIR / "alembic.ini"))
    config.attributes["database_url"] = url
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def migrated_database() -> str:
    if not TEST_DATABASE_URL:
        if os.environ.get("REQUIRE_TEST_DATABASE"):
            pytest.fail("REQUIRE_TEST_DATABASE is set but TEST_DATABASE_URL is not")
        pytest.skip("set TEST_DATABASE_URL to a disposable Postgres database")
    _reset_schema_and_migrate(TEST_DATABASE_URL)
    return TEST_DATABASE_URL


@pytest.fixture
async def db(migrated_database: str, app: FastAPI) -> AsyncIterator[AsyncSession]:
    """Clean tables before each test; a session on the app's own engine."""
    async with app.state.engine.begin() as conn:
        await conn.execute(text(f"truncate {TABLES} restart identity cascade"))
    async with app.state.sessionmaker() as session:
        yield session


@dataclass
class AppUser:
    id: uuid.UUID
    email: str
    token: str
    headers: dict[str, str]


class MakeUser(Protocol):
    async def __call__(
        self, *roles: Role, status: UserStatus = ..., email: str | None = ...
    ) -> AppUser: ...


@pytest.fixture
def make_user(db: AsyncSession, auth: FakeAuthProvider) -> MakeUser:
    """Create a confirmed auth user plus `users` row with the given roles."""
    counter = 0

    async def factory(
        *roles: Role, status: UserStatus = UserStatus.ACTIVE, email: str | None = None
    ) -> AppUser:
        nonlocal counter
        counter += 1
        address = email or f"user{counter}-{'-'.join(roles) or 'none'}@example.org"
        fake = auth.add_user(address, "correct horse 1", full_name=f"User {counter}")
        db.add(User(id=fake.id, email=address, full_name=fake.full_name, status=status.value))
        await db.flush()
        for role in roles:
            db.add(UserRole(user_id=fake.id, role=role.value))
        await db.commit()
        token = auth.token_for(address)
        return AppUser(fake.id, address, token, {"Authorization": f"Bearer {token}"})

    return factory
