"""Schema checks against the migrated test database."""

from datetime import UTC, datetime

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lecture_assistant.core.db import Base
from lecture_assistant.entrypoints.worker import ensure_analytics_partitions
from tests.conftest import AppUser, MakeUser
from tests.helpers import scalar


def _diff(connection: Connection) -> list[object]:
    import importlib  # noqa: PLC0415

    env = importlib.import_module("lecture_assistant.models")  # registers every model
    assert env
    context = MigrationContext.configure(
        connection, opts={"include_object": _include_object, "compare_type": True}
    )
    return list(compare_metadata(context, Base.metadata))


def _include_object(obj: object, name: str | None, type_: str, *_: object) -> bool:
    if type_ == "table" and name is not None:
        return name != "alembic_version" and not name.startswith("analytics_events_y")
    return True


async def test_models_match_migrations(migrated_database: str) -> None:
    engine = create_async_engine(migrated_database)
    async with engine.connect() as conn:
        diff = await conn.run_sync(_diff)
    await engine.dispose()
    assert diff == []


async def test_rls_is_enabled_on_every_table(db: AsyncSession) -> None:
    without_rls = await db.execute(
        text(
            "select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace"
            " where n.nspname = 'public' and c.relkind in ('r', 'p')"
            " and relname <> 'alembic_version' and not relrowsecurity"
        )
    )
    assert without_rls.scalars().all() == []


async def test_monthly_partitions_exist_and_job_is_idempotent(
    db: AsyncSession, migrated_database: str
) -> None:
    today = datetime.now(UTC).date()
    current = f"analytics_events_y{today:%Y}m{today:%m}"
    assert await scalar(db, "select to_regclass(:name)::text", name=f"public.{current}") == current

    engine = create_async_engine(migrated_database)
    created = await ensure_analytics_partitions({"engine": engine}, months_ahead=14)
    again = await ensure_analytics_partitions({"engine": engine}, months_ahead=14)
    await engine.dispose()

    assert created == again == 15
    count = await scalar(
        db,
        "select count(*) from pg_inherits where inhparent = 'public.analytics_events'::regclass",
    )
    assert count >= 15


@pytest.mark.parametrize("role", ["anon", "authenticated"])
async def test_public_client_roles_cannot_read(db: AsyncSession, role: str) -> None:
    exists = await scalar(db, "select count(*) from pg_roles where rolname = :r", r=role)
    if not exists:
        pytest.skip(f"role {role} not present in this Postgres")
    allowed = await scalar(db, "select has_table_privilege(:r, 'public.users', 'select')", r=role)
    assert allowed is False


async def test_user_emails_are_unique_case_insensitively(
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    from sqlalchemy.exc import IntegrityError  # noqa: PLC0415

    user: AppUser = await make_user(email="ada@example.org")
    with pytest.raises(IntegrityError):
        await db.execute(
            text("insert into users (id, email) values (gen_random_uuid(), 'ADA@example.org')")
        )
    await db.rollback()
    assert user.email == "ada@example.org"
