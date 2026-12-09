"""Recording sessions (teachers) and the live state of a lecture (course members).

The phone streams audio to the separate `ingest` process with a single-use ticket issued
here (ADR 0016). Every change of a recording writes an audit row.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.config import Settings
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import ConflictError
from lecture_assistant.lectures.models import LectureStatus
from lecture_assistant.lectures.router import LectureArchivedError, UnknownLanguageError
from lecture_assistant.lectures.service import LectureScope, lecture_scope
from lecture_assistant.live.models import OPEN_STATUSES, RecordingSession, RecordingStatus
from lecture_assistant.live.schemas import (
    LiveState,
    RecorderTicket,
    RecordingSessionOut,
    SegmentOut,
    StartRecordingRequest,
)
from lecture_assistant.live.service import (
    RecordingScope,
    issue_ticket,
    live_transcript,
    recording_scope,
    session_view,
)
from lecture_assistant.policy import Action
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment
from lecture_assistant.transcripts.translation import readable_language, units_for

router = APIRouter(prefix="/api/v1", tags=["live"])

SNAPSHOT_SEGMENTS = 200
MAX_SEGMENTS = 500


class RecordingInProgressError(ConflictError):
    code = "recording-in-progress"
    title = "This lecture is already being recorded"


def _ticket(session: RecordingSession, settings: Settings, ticket: str) -> RecorderTicket:
    assert session.ticket_expires_at is not None  # noqa: S101 - set by issue_ticket
    return RecorderTicket(
        session=session_view(session),
        ticket=ticket,
        ingest_url=settings.ingest_public_url,
        expires_at=session.ticket_expires_at,
    )


@router.post(
    "/lectures/{lecture_id}/recording-sessions",
    status_code=status.HTTP_201_CREATED,
    operation_id="startRecording",
)
async def start_recording(
    body: StartRecordingRequest,
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_RECORD))],
) -> RecorderTicket:
    """Open a recording and get a ticket for the recorder WebSocket."""
    scope.course.require_writable()
    lecture = scope.lecture
    if lecture.status == LectureStatus.ARCHIVED.value:
        raise LectureArchivedError()
    open_session = await db.scalar(
        select(RecordingSession.id).where(
            RecordingSession.lecture_id == lecture.id,
            RecordingSession.status.in_(OPEN_STATUSES),
        )
    )
    if open_session is not None:
        raise RecordingInProgressError()
    await live_transcript(db, lecture.id)
    session = RecordingSession(
        lecture_id=lecture.id,
        started_by=scope.course.principal.id,
        consent_confirmed_at=now_utc(),
        asr_provider=settings.asr_provider,
        language=lecture.source_language,
        device_info=body.device_info.model_dump(exclude_none=True) if body.device_info else None,
        gaps=[],
    )
    ticket = issue_ticket(session, settings.recorder_ticket_seconds)
    db.add(session)
    try:
        await db.flush()
    except IntegrityError as exc:  # two starts at once: the partial unique index wins
        await db.rollback()
        raise RecordingInProgressError() from exc
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="recording.started",
        target_type="lecture",
        target_id=lecture.id,
        after={"session_id": str(session.id), "consent_confirmed": True},
    )
    await db.commit()
    await db.refresh(session)
    return _ticket(session, settings, ticket)


@router.post("/recording-sessions/{session_id}/ticket", operation_id="renewRecorderTicket")
async def renew_ticket(
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[RecordingScope, Depends(recording_scope(Action.RECORDING_CONTROL))],
) -> RecorderTicket:
    """A new single-use ticket, e.g. to reconnect after the network dropped."""
    scope.require_open()
    ticket = issue_ticket(scope.session, settings.recorder_ticket_seconds)
    record_audit(
        db,
        actor_id=scope.principal.id,
        action="recording.ticket_renewed",
        target_type="lecture",
        target_id=scope.session.lecture_id,
        after={"session_id": str(scope.session.id)},
    )
    await db.commit()
    await db.refresh(scope.session)
    return _ticket(scope.session, settings, ticket)


async def _set_status(
    db: DbSession, scope: RecordingScope, target: RecordingStatus, action: str
) -> RecordingSessionOut:
    scope.require_open()
    session = scope.session
    before = session.status
    if before != target.value:
        session.status = target.value
        changes: dict[str, Any] = {"status": target.value}
        if target is RecordingStatus.ENDED:
            session.ended_at = now_utc()
            session.ticket_hash = None
            session.ticket_expires_at = None
        record_audit(
            db,
            actor_id=scope.principal.id,
            action=action,
            target_type="lecture",
            target_id=session.lecture_id,
            before={"session_id": str(session.id), "status": before},
            after={"session_id": str(session.id), **changes},
        )
        await db.commit()
        await db.refresh(session)
    return session_view(session)


@router.post("/recording-sessions/{session_id}/pause", operation_id="pauseRecording")
async def pause_recording(
    db: DbSession,
    scope: Annotated[RecordingScope, Depends(recording_scope(Action.RECORDING_CONTROL))],
) -> RecordingSessionOut:
    return await _set_status(db, scope, RecordingStatus.PAUSED, "recording.paused")


@router.post("/recording-sessions/{session_id}/resume", operation_id="resumeRecording")
async def resume_recording(
    db: DbSession,
    scope: Annotated[RecordingScope, Depends(recording_scope(Action.RECORDING_CONTROL))],
) -> RecordingSessionOut:
    return await _set_status(db, scope, RecordingStatus.LIVE, "recording.resumed")


@router.post("/recording-sessions/{session_id}/stop", operation_id="stopRecording")
async def stop_recording(
    db: DbSession,
    scope: Annotated[RecordingScope, Depends(recording_scope(Action.RECORDING_CONTROL))],
) -> RecordingSessionOut:
    """End the recording from any device. The phone normally stops through the
    WebSocket, which waits for buffered audio first; this is the fallback."""
    return await _set_status(db, scope, RecordingStatus.ENDED, "recording.stopped")


@router.get("/lectures/{lecture_id}/live/state", operation_id="getLiveState")
async def live_state(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LIVE_STATE_READ))],
    after_seq: Annotated[int | None, Query(ge=-1)] = None,
    lang: Annotated[str | None, Query(max_length=12)] = None,
) -> LiveState:
    """The current (or latest) recording and transcript lines. Without `after_seq`, the
    last 200 lines; with it, up to 500 lines after that one (polling). With `lang`,
    also the stored translations of those lines (ADR 0025)."""
    if lang is not None and not await readable_language(db, lang):
        raise UnknownLanguageError()
    lecture_id = scope.lecture.id
    session = await db.scalar(
        select(RecordingSession)
        .where(
            RecordingSession.lecture_id == lecture_id,
            # An upload in progress is not a live lecture (ADR 0030).
            RecordingSession.status != RecordingStatus.UPLOADING.value,
        )
        .order_by(
            RecordingSession.status.in_(OPEN_STATUSES).desc(),
            RecordingSession.started_at.desc(),
        )
        .limit(1)
    )
    transcript_id = await db.scalar(
        select(Transcript.id).where(Transcript.lecture_id == lecture_id, Transcript.kind == "live")
    )
    segments: list[TranscriptSegment] = []
    if transcript_id is not None:
        query = select(TranscriptSegment).where(TranscriptSegment.transcript_id == transcript_id)
        if after_seq is None:
            rows = await db.scalars(
                query.order_by(TranscriptSegment.seq.desc()).limit(SNAPSHOT_SEGMENTS)
            )
            segments = sorted(rows, key=lambda seg: seg.seq)
        else:
            rows = await db.scalars(
                query.where(TranscriptSegment.seq > after_seq)
                .order_by(TranscriptSegment.seq)
                .limit(MAX_SEGMENTS)
            )
            segments = list(rows)
    translations = (
        await units_for(db, transcript_id, lang, segments[0].seq, segments[-1].seq)
        if lang is not None and transcript_id is not None and segments
        else []
    )
    return LiveState(
        translations=translations,
        session=session_view(session) if session else None,
        segments=[
            SegmentOut(
                seq=seg.seq,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                text=seg.text,
                recording_session_id=seg.recording_session_id,
            )
            for seg in segments
        ],
    )
