"""Lectures inside a course (blueprint section 8)."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base
from lecture_assistant.core.models import TimestampMixin


class LectureStatus(StrEnum):
    """Stored states. Upcoming/past are derived from `scheduled_start`; live and
    processing states arrive with recording in Phase 3 (ADR 0015)."""

    SCHEDULED = "scheduled"
    ARCHIVED = "archived"


class Lecture(TimestampMixin, Base):
    __tablename__ = "lectures"
    __table_args__ = (
        CheckConstraint("status in ('scheduled', 'archived')", name="status"),
        CheckConstraint(
            "scheduled_end is null or scheduled_end > scheduled_start", name="end_after_start"
        ),
        Index("ix_lectures_course_start", "course_id", "scheduled_start"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_language: Mapped[str] = mapped_column(Text, ForeignKey("languages.code"), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="scheduled")
    # Random token in the lecture link; it only opens the lecture for course members.
    invite_token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Students see the current transcript only once a teacher has published it (ADR 0021).
    transcript_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    transcript_published_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Notes, summary and flashcards: published together by a teacher (ADR 0026).
    materials_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    materials_published_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
