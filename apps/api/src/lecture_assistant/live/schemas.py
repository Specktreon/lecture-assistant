"""Recording session and live state bodies."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from lecture_assistant.live.models import RecordingStatus
from lecture_assistant.transcripts.schemas import TranslationOut


class DeviceInfo(BaseModel):
    user_agent: Annotated[str, StringConstraints(max_length=300)] | None = None


class StartRecordingRequest(BaseModel):
    # The teacher confirms that everyone present was told about the recording.
    consent_confirmed: Literal[True]
    device_info: DeviceInfo | None = None


class Gap(BaseModel):
    from_ms: int
    to_ms: int
    kind: Literal["network", "capture"]


class RecordingSessionOut(BaseModel):
    id: uuid.UUID
    lecture_id: uuid.UUID
    status: RecordingStatus
    started_at: datetime
    ended_at: datetime | None
    duration_ms: int | None
    last_seq: int
    gaps: list[Gap]
    asr_provider: str
    language: str


class RecorderTicket(BaseModel):
    """Single-use pass for the recorder WebSocket: `{ingest_url}/ws/v1/record/{id}?ticket=`."""

    session: RecordingSessionOut
    ticket: str
    ingest_url: str
    expires_at: datetime


class SegmentOut(BaseModel):
    seq: int
    start_ms: int
    end_ms: int
    text: str
    recording_session_id: uuid.UUID | None


class LiveState(BaseModel):
    """The open recording (or the latest one) and transcript lines after `after_seq`."""

    session: RecordingSessionOut | None
    segments: list[SegmentOut] = Field(max_length=500)
    # Translated sentences overlapping `segments`, in the requested language.
    translations: list[TranslationOut] = Field(default_factory=list)


class LiveSnapshot(LiveState):
    """Authoritative live tail plus the recorder connection's most recent status."""

    source_status: Literal["live", "paused", "reconnecting_source", "ended"] | None = None
