"""Background processing jobs, stored in Postgres (ADR 0020).

A job row is written in the same transaction as the change that needs it (for
example, a recording ending), so no work is lost if Redis or the worker is down.
The worker claims rows with `FOR UPDATE SKIP LOCKED`.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class JobKind(StrEnum):
    FINAL_TRANSCRIPT = "final_transcript"
    TRANSLATE_TRANSCRIPT = "translate_transcript"
    GENERATE_MATERIALS = "generate_materials"


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        CheckConstraint("status in ('pending', 'running', 'succeeded', 'failed')", name="status"),
        CheckConstraint(
            "kind in ('final_transcript', 'translate_transcript', 'generate_materials')",
            name="kind",
        ),
        Index("ix_processing_jobs_due", "status", "run_after"),
        Index("ix_processing_jobs_lecture", "lecture_id", "created_at"),
        # One waiting job per lecture and kind: a second request joins the first.
        Index(
            "uq_processing_jobs_pending",
            "lecture_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    lecture_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lectures.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # A short error code or exception type; never transcript text or personal data.
    last_error: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
