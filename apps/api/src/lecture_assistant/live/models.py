"""Recording sessions and archived audio (blueprint section 8, ADR 0016)."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from lecture_assistant.core.db import Base


class RecordingStatus(StrEnum):
    LIVE = "live"
    PAUSED = "paused"
    ENDED = "ended"
    # An existing recording being uploaded (ADR 0030); becomes `ended` when complete.
    UPLOADING = "uploading"


OPEN_STATUSES = (RecordingStatus.LIVE.value, RecordingStatus.PAUSED.value)


class RecordingSession(Base):
    """One continuous recording attempt. A lecture can have several (after a crash)."""

    __tablename__ = "recording_sessions"
    __table_args__ = (
        CheckConstraint("status in ('live', 'paused', 'ended', 'uploading')", name="status"),
        Index("ix_recording_sessions_lecture", "lecture_id"),
        # At most one open recording per lecture.
        Index(
            "uq_recording_sessions_open_lecture",
            "lecture_id",
            unique=True,
            postgresql_where=text("status in ('live', 'paused')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    lecture_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lectures.id", ondelete="CASCADE"), nullable=False
    )
    started_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="live")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The teacher confirmed that everyone present was told about the recording.
    consent_confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    asr_provider: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(Text, ForeignKey("languages.code"), nullable=False)
    device_info: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Highest frame number received with every earlier frame present (-1: none yet).
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default="-1")
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # [{from_ms, to_ms, kind: "network" | "capture"}]
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    # SHA-256 of the current single-use recorder ticket; cleared when it is used.
    ticket_hash: Mapped[str | None] = mapped_column(Text, unique=True)
    ticket_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AudioChunk(Base):
    """An archived 30-second piece of a recording (WAV, PCM16 mono 16 kHz)."""

    __tablename__ = "audio_chunks"
    __table_args__ = (UniqueConstraint("session_id", "seq_from"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("recording_sessions.id", ondelete="CASCADE"), nullable=False
    )
    seq_from: Mapped[int] = mapped_column(Integer, nullable=False)
    seq_to: Mapped[int] = mapped_column(Integer, nullable=False)
    start_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)  # sha256 hex of the stored file
    missing_frames: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Recording(Base):
    """The assembled audio of one recording session, for batch ASR and playback."""

    __tablename__ = "recordings"
    __table_args__ = (Index("ix_recordings_lecture", "lecture_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    lecture_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lectures.id", ondelete="CASCADE"), nullable=False
    )
    recording_session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("recording_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    codec: Mapped[str] = mapped_column(Text, nullable=False, server_default="wav-pcm16-16k")
    duration_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    checksum: Mapped[str] = mapped_column(Text, nullable=False)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
