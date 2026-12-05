"""Courses, teacher assignments and student enrollments (blueprint section 8)."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base
from lecture_assistant.core.models import TimestampMixin


class CourseStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class TeacherRole(StrEnum):
    OWNER = "owner"
    ASSISTANT = "assistant"


class EnrollmentStatus(StrEnum):
    ACTIVE = "active"
    REMOVED = "removed"


class JoinedVia(StrEnum):
    CODE = "code"
    LINK = "link"


class Course(TimestampMixin, Base):
    __tablename__ = "courses"
    __table_args__ = (
        CheckConstraint("status in ('active', 'archived')", name="status"),
        Index("ix_courses_institution_status", "institution_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    # One institution in the pilot, so nullable until multi-tenancy arrives.
    institution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("institutions.id", ondelete="RESTRICT")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False, server_default="")  # e.g. INF-301
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    join_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    join_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class CourseTeacher(Base):
    __tablename__ = "course_teachers"
    __table_args__ = (
        CheckConstraint("role in ('owner', 'assistant')", name="role"),
        Index("ix_course_teachers_user", "user_id"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="owner")
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CourseEnrollment(Base):
    """Student membership. Removal keeps the row (status `removed`); joining again with
    the code reactivates it (ADR 0014)."""

    __tablename__ = "course_enrollments"
    __table_args__ = (
        CheckConstraint("status in ('active', 'removed')", name="status"),
        CheckConstraint("joined_via in ('code', 'link')", name="joined_via"),
        Index("ix_course_enrollments_user_status", "user_id", "status"),
    )

    course_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    joined_via: Mapped[str] = mapped_column(Text, nullable=False, server_default="code")
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    removed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
