"""App sessions and the analytics event stream (monthly range partitions)."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base


class UserSession(Base):
    """One app session: starts on the first authenticated request, ends on logout or
    after 30 minutes without requests."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        CheckConstraint("end_reason in ('logout', 'timeout')", name="end_reason"),
        Index("ix_user_sessions_user_started", "user_id", "started_at"),
        Index(
            "ix_user_sessions_open",
            "user_id",
            unique=True,
            postgresql_where=text("ended_at is null"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_reason: Mapped[str | None] = mapped_column(Text)
    ua_family: Mapped[str | None] = mapped_column(Text)


class AnalyticsEvent(Base):
    """Validated product events. Partitioned by month on `occurred_at`; partitions are
    created by the migration and by the worker's daily `ensure_analytics_partitions` job."""

    __tablename__ = "analytics_events"
    __table_args__ = (
        PrimaryKeyConstraint("id", "occurred_at"),
        UniqueConstraint("event_id", "occurred_at"),
        Index("ix_analytics_events_occurred_brin", "occurred_at", postgresql_using="brin"),
        Index("ix_analytics_events_name_occurred", "event_name", "occurred_at"),
        Index("ix_analytics_events_course_occurred", "course_id", "occurred_at"),
        Index("ix_analytics_events_user_occurred", "user_id", "occurred_at"),
        {"postgresql_partition_by": "RANGE (occurred_at)"},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    event_id: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    event_name: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    course_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    lecture_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    properties: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    client: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class DailyMetric(Base):
    """One rolled-up number for one local day (ADR 0028). `scope` says what `key` names:
    platform (empty key), course, lecture (UUIDs), language (code) or job (kind).
    Rebuilt idempotently by `analytics/rollup.py`; holds no personal data."""

    __tablename__ = "daily_metrics"
    __table_args__ = (
        PrimaryKeyConstraint("day", "scope", "key", "metric"),
        CheckConstraint(
            "scope in ('platform', 'course', 'lecture', 'language', 'job')", name="scope"
        ),
        Index("ix_daily_metrics_scope_metric_day", "scope", "metric", "day"),
    )

    day: Mapped[date] = mapped_column(Date, nullable=False)
    scope: Mapped[str] = mapped_column(Text, nullable=False)
    key: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    metric: Mapped[str] = mapped_column(Text, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    computed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
