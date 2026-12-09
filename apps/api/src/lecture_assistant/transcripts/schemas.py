"""Transcript review and reading bodies (Milestone G, ADR 0021)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from lecture_assistant.transcripts.models import TranscriptKind

SegmentText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
]


class WordOut(BaseModel):
    text: str
    start_ms: int
    end_ms: int
    probability: float | None = None


class TranslationOut(BaseModel):
    """One translated sentence: covers lines `seq_from..seq_to` (ADR 0025)."""

    seq_from: int
    seq_to: int
    lang: str
    text: str


class TranscriptSegmentOut(BaseModel):
    seq: int
    start_ms: int
    end_ms: int
    text: str
    recording_session_id: uuid.UUID | None
    confidence: float | None = None
    # Word timings for the review screen (staff only; empty after a correction).
    words: list[WordOut] = Field(default_factory=list)


class TranscriptVersionOut(BaseModel):
    id: uuid.UUID
    kind: TranscriptKind
    version: int
    model: str | None
    created_at: datetime


class ProcessingStatus(BaseModel):
    status: Literal["pending", "running", "succeeded", "failed"]
    attempts: int
    error: str | None
    updated_at: datetime


class RecordingAudio(BaseModel):
    """Playable audio of one recording session. `url` is a short-lived signed path on
    this API (an `<audio>` element cannot send the bearer token)."""

    id: uuid.UUID
    recording_session_id: uuid.UUID
    duration_ms: int
    url: str
    expires_at: datetime
    # When retention deletes this audio (ADR 0029).
    delete_after: datetime


class TranscriptView(BaseModel):
    """The lecture's current transcript, a page of lines after `after_seq`.

    Staff also see processing status, audio and word timings; students only see a
    published transcript."""

    transcript: TranscriptVersionOut | None
    published_at: datetime | None
    can_edit: bool
    segments: list[TranscriptSegmentOut] = Field(max_length=1000)
    has_more: bool
    processing: ProcessingStatus | None = None
    recordings: list[RecordingAudio] = Field(default_factory=list)
    # Some audio of this lecture was deleted (by retention or a teacher).
    audio_deleted: bool = False
    translations: list[TranslationOut] = Field(default_factory=list)
    # With `lang`: the transcript is still being translated (a job is waiting or
    # running), so lines without a translation may get one soon.
    translating: bool = False


class CorrectSegmentRequest(BaseModel):
    # The transcript version the teacher was looking at: edits never land on a newer one.
    transcript_id: uuid.UUID
    text: SegmentText


class CorrectedSegment(BaseModel):
    transcript: TranscriptVersionOut
    segment: TranscriptSegmentOut


class TranscriptPublication(BaseModel):
    published_at: datetime | None
