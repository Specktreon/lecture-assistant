"""Shared reference tables: languages, institutions, system settings."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Language(Base):
    """Content languages (live translation, materials). Extensible without code changes."""

    __tablename__ = "languages"

    code: Mapped[str] = mapped_column(Text, primary_key=True)  # BCP 47, e.g. "zh-Hans"
    name: Mapped[str] = mapped_column(Text, nullable=False)  # English name
    native_name: Mapped[str] = mapped_column(Text, nullable=False)
    rtl: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    enabled_for_live: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )


class Institution(TimestampMixin, Base):
    """Tenant boundary for multi-university later. One row in the pilot."""

    __tablename__ = "institutions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    domain_allowlist: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )


class SystemSetting(Base):
    """Admin-configurable settings, one JSON value per key."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
