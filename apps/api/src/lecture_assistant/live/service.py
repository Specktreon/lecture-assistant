"""Recording sessions: tickets, lookups, the live transcript row."""

import hashlib
import secrets
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.deps import get_principal
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import ConflictError, NotFoundError
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.lectures.service import LectureScope, authorize_lecture
from lecture_assistant.live.models import OPEN_STATUSES, RecordingSession, RecordingStatus
from lecture_assistant.live.schemas import Gap, RecordingSessionOut
from lecture_assistant.policy import Action, Principal
from lecture_assistant.transcripts.models import Transcript, TranscriptKind


class RecordingEndedError(ConflictError):
    code = "recording-ended"
    title = "This recording has ended"


def ticket_hash(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


def issue_ticket(session: RecordingSession, seconds: int) -> str:
    """Store the hash of a fresh single-use ticket on the session; return the ticket."""
    ticket = secrets.token_urlsafe(32)
    session.ticket_hash = ticket_hash(ticket)
    session.ticket_expires_at = now_utc() + timedelta(seconds=seconds)
    return ticket


async def redeem_ticket(
    db: AsyncSession, session_id: uuid.UUID, ticket: str
) -> RecordingSession | None:
    """The open session this ticket unlocks, once. The ticket is spent on success."""
    session = await db.scalar(
        select(RecordingSession)
        .where(
            RecordingSession.id == session_id,
            RecordingSession.ticket_hash == ticket_hash(ticket),
            RecordingSession.ticket_expires_at > now_utc(),
            RecordingSession.status.in_(OPEN_STATUSES),
        )
        .with_for_update()
    )
    if session is None:
        return None
    session.ticket_hash = None
    session.ticket_expires_at = None
    await db.commit()
    return session


async def live_transcript(db: AsyncSession, lecture_id: uuid.UUID) -> Transcript:
    """The lecture's live transcript, created on first use."""
    # Two recorders may start the first recording together. Lock the parent before
    # checking for its transcript, so creation never races its unique constraints.
    await db.execute(select(Lecture.id).where(Lecture.id == lecture_id).with_for_update())
    transcript = await db.scalar(
        select(Transcript).where(
            Transcript.lecture_id == lecture_id,
            Transcript.kind == TranscriptKind.LIVE.value,
            Transcript.version == 1,
        )
    )
    if transcript is None:
        has_current = await db.scalar(
            select(Transcript.id).where(Transcript.lecture_id == lecture_id, Transcript.is_current)
        )
        transcript = Transcript(
            lecture_id=lecture_id,
            kind=TranscriptKind.LIVE.value,
            version=1,
            is_current=has_current is None,
        )
        db.add(transcript)
        await db.flush()
    return transcript


def session_view(session: RecordingSession) -> RecordingSessionOut:
    return RecordingSessionOut(
        id=session.id,
        lecture_id=session.lecture_id,
        status=RecordingStatus(session.status),
        started_at=session.started_at,
        ended_at=session.ended_at,
        duration_ms=session.duration_ms,
        last_seq=session.last_seq,
        gaps=[Gap.model_validate(gap) for gap in session.gaps],
        asr_provider=session.asr_provider,
        language=session.language,
    )


@dataclass(frozen=True)
class RecordingScope:
    session: RecordingSession
    lecture: LectureScope

    @property
    def principal(self) -> Principal:
        return self.lecture.course.principal

    def require_open(self) -> None:
        if self.session.status not in OPEN_STATUSES:
            raise RecordingEndedError()


def recording_scope(action: Action) -> Callable[..., Coroutine[Any, Any, RecordingScope]]:
    """Dependency for `/recording-sessions/{session_id}/...`: 404 outside the course."""

    async def dependency(
        session_id: uuid.UUID,
        db: DbSession,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> RecordingScope:
        # Control requests can overlap (e.g. stop on one device, resume on another).
        # Re-read after acquiring the lock so an ended recording cannot be revived.
        session = await db.scalar(
            select(RecordingSession)
            .where(RecordingSession.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if session is None:
            raise NotFoundError()
        lecture = await authorize_lecture(
            db, principal, await db.get(Lecture, session.lecture_id), action
        )
        return RecordingScope(session=session, lecture=lecture)

    dependency.policy_action = action  # type: ignore[attr-defined]
    return dependency
