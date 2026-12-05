"""Alembic environment (async). Migrates only the `public` schema."""

import asyncio
from typing import Literal

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.sql.schema import SchemaItem

from lecture_assistant import models  # noqa: F401 - registers every table on Base.metadata
from lecture_assistant.core.config import get_settings
from lecture_assistant.core.db import Base

target_metadata = Base.metadata
ANALYTICS_PARTITION_PREFIX = "analytics_events_y"


def _include_object(
    obj: SchemaItem,
    name: str | None,
    type_: Literal[
        "schema",
        "table",
        "column",
        "index",
        "unique_constraint",
        "foreign_key_constraint",
        "check_constraint",
    ],
    reflected: bool,
    compare_to: SchemaItem | None,
) -> bool:
    # Supabase owns `auth`, `storage` and others: autogenerate must never touch them.
    if type_ == "table":
        # Monthly partitions are created by SQL, not declared as models.
        if name == "alembic_version" or (
            name is not None and name.startswith(ANALYTICS_PARTITION_PREFIX)
        ):
            return False
        return getattr(obj, "schema", None) in (None, "public")
    return True


def _database_url() -> str:
    # Tests pass the URL explicitly; everything else reads DATABASE_URL via Settings.
    url = context.config.attributes.get("database_url")
    return url if isinstance(url, str) else get_settings().database_url


def _configure(connection: Connection | None = None, url: str | None = None) -> None:
    context.configure(
        connection=connection,
        url=url,
        target_metadata=target_metadata,
        include_schemas=False,
        include_object=_include_object,
        version_table_schema="public",
        compare_type=True,
    )


def run_migrations_offline() -> None:
    _configure(url=_database_url(), connection=None)
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection: Connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connection_from_caller = context.config.attributes.get("connection")
    if isinstance(connection_from_caller, Connection):
        _run_sync(connection_from_caller)
        return
    engine = create_async_engine(_database_url())
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
