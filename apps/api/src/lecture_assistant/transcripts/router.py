"""Transcript review (teachers) and reading (students) — Milestone G, ADR 0021.

Staff see the current version at once, with processing status, word timings and audio.
Students see it only after the teacher publishes it; before that it does not exist
for them (404). Corrections, publication and reprocessing are audited.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from lecture_assistant.analytics.service import now_utc, record_server_event
from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import ConflictError, NotFoundError
from lecture_assistant.jobs.models import JobKind, JobStatus
from lecture_assistant.jobs.service import enqueue, latest_job
from lecture_assistant.lectures.router import UnknownLanguageError
from lecture_assistant.lectures.service import LectureScope, lecture_scope
from lecture_assistant.live.models import OPEN_STATUSES, Recording, RecordingSession
from lecture_assistant.live.storage import LocalAudioStore
from lecture_assistant.policy import Action
from lecture_assistant.retention.service import audio_due_at, delete_audio, load_policy
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment
from lecture_assistant.transcripts.schemas import (
    CorrectedSegment,
    CorrectSegmentRequest,
    ProcessingStatus,
    RecordingAudio,
    TranscriptPublication,
    TranscriptSegmentOut,
    TranscriptVersionOut,
    TranscriptView,
    WordOut,
)
from lecture_assistant.transcripts.service import (
    current_transcript,
    lock_lecture,
    sign_audio,
    verify_audio,
    working_copy,
)
from lecture_assistant.transcripts.translation import drop_units_over, readable_language, units_for

router = APIRouter(prefix="/api/v1", tags=["transcripts"])

DEFAULT_PAGE = 500
MAX_PAGE = 1000


class TranscriptNotPublishedError(NotFoundError):
    code = "transcript-not-published"
    title = "This transcript is not published yet"


class TranscriptChangedError(ConflictError):
    code = "transcript-changed"
    title = "The transcript changed; reload it before editing"


class TranscriptEmptyError(ConflictError):
    code = "transcript-empty"
    title = "There is no transcript to publish yet"


class NothingToProcessError(ConflictError):
    code = "nothing-to-process"
    title = "There is no finished recording to transcribe"


class AudioDeletedError(ConflictError):
    code = "audio-deleted"
    title = "The audio of this lecture was deleted"


class AudioInUseError(ConflictError):
    code = "audio-in-use"
    title = "The audio is still being recorded or transcribed"


def _version(transcript: Transcript) -> TranscriptVersionOut:
    return TranscriptVersionOut.model_validate(transcript, from_attributes=True)


def _segment(row: TranscriptSegment, *, with_words: bool) -> TranscriptSegmentOut:
    return TranscriptSegmentOut(
        seq=row.seq,
        start_ms=row.start_ms,
        end_ms=row.end_ms,
        text=row.text,
        recording_session_id=row.recording_session_id,
        confidence=row.confidence,
        words=[WordOut.model_validate(w) for w in row.words or []] if with_words else [],
    )


@router.get("/lectures/{lecture_id}/transcript", operation_id="getTranscript")
async def get_transcript(
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.TRANSCRIPT_READ))],
    after_seq: Annotated[int, Query(ge=-1)] = -1,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    lang: Annotated[str | None, Query(max_length=12)] = None,
) -> TranscriptView:
    """The current transcript, `limit` lines after `after_seq`. With `lang`, also the
    stored translations of those lines (ADR 0025)."""
    lecture = scope.lecture
    staff = scope.manage
    if not staff and lecture.transcript_published_at is None:
        raise TranscriptNotPublishedError()
    if lang is not None and not await readable_language(db, lang):
        raise UnknownLanguageError()
    transcript = await current_transcript(db, lecture.id)
    rows: list[TranscriptSegment] = []
    if transcript is not None:
        rows = list(
            await db.scalars(
                select(TranscriptSegment)
                .where(
                    TranscriptSegment.transcript_id == transcript.id,
                    TranscriptSegment.seq > after_seq,
                )
                .order_by(TranscriptSegment.seq)
                .limit(limit + 1)
            )
        )
    view = TranscriptView(
        transcript=_version(transcript) if transcript is not None else None,
        published_at=lecture.transcript_published_at,
        can_edit=staff,
        segments=[_segment(row, with_words=staff) for row in rows[:limit]],
        has_more=len(rows) > limit,
    )
    page = rows[:limit]
    if lang is not None and transcript is not None and page:
        view.translations = await units_for(db, transcript.id, lang, page[0].seq, page[-1].seq)
        job = await latest_job(db, lecture.id, JobKind.TRANSLATE_TRANSCRIPT)
        view.translating = job is not None and job.status in {
            JobStatus.PENDING.value,
            JobStatus.RUNNING.value,
        }
    if staff:
        job = await latest_job(db, lecture.id, JobKind.FINAL_TRANSCRIPT)
        if job is not None:
            view.processing = ProcessingStatus(
                status=job.status,  # type: ignore[arg-type]
                attempts=job.attempts,
                error=job.last_error,
                updated_at=job.updated_at,
            )
        recordings = await db.execute(
            select(Recording, RecordingSession)
            .join(RecordingSession, RecordingSession.id == Recording.recording_session_id)
            .where(Recording.lecture_id == lecture.id)
            .order_by(RecordingSession.started_at)
        )
        secret = settings.hash_salt.get_secret_value()
        policy = await load_policy(db)
        for recording, session in recordings.all():
            if recording.deleted_at is not None:
                view.audio_deleted = True
                continue
            url, expires_at = sign_audio(secret, recording.id, settings.audio_link_seconds)
            view.recordings.append(
                RecordingAudio(
                    id=recording.id,
                    recording_session_id=recording.recording_session_id,
                    duration_ms=recording.duration_ms,
                    url=url,
                    expires_at=expires_at,
                    delete_after=audio_due_at(recording, session, lecture, policy),
                )
            )
    return view


@router.patch(
    "/lectures/{lecture_id}/transcript/segments/{seq}", operation_id="correctTranscriptSegment"
)
async def correct_segment(
    seq: int,
    body: CorrectSegmentRequest,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.TRANSCRIPT_EDIT))],
) -> CorrectedSegment:
    """Correct one line. The first correction copies the current version into a new
    `corrected` version; later ones edit that copy."""
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    current = await current_transcript(db, lecture.id)
    if current is None or current.id != body.transcript_id:
        raise TranscriptChangedError()
    target = await working_copy(db, current)
    row = await db.scalar(
        select(TranscriptSegment).where(
            TranscriptSegment.transcript_id == target.id, TranscriptSegment.seq == seq
        )
    )
    if row is None:
        raise NotFoundError()
    before = row.text
    if before != body.text:
        row.text = body.text
        row.words = None  # timings belonged to the recognised words
        # Its sentence is translated again by the job (blueprint PL4).
        await drop_units_over(db, target.id, seq)
        await enqueue(db, lecture.id, JobKind.TRANSLATE_TRANSCRIPT)
        record_audit(
            db,
            actor_id=scope.course.principal.id,
            action="transcript.segment_corrected",
            target_type="lecture",
            target_id=lecture.id,
            before={"transcript_id": str(target.id), "seq": seq, "text": before},
            after={"transcript_id": str(target.id), "seq": seq, "text": body.text},
        )
        record_server_event(
            db,
            "transcript.segment_corrected",
            user_id=scope.course.principal.id,
            course_id=lecture.course_id,
            lecture_id=lecture.id,
        )
    await db.commit()
    return CorrectedSegment(transcript=_version(target), segment=_segment(row, with_words=True))


async def _set_published(
    db: DbSession, scope: LectureScope, *, publish: bool
) -> TranscriptPublication:
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    before = lecture.transcript_published_at
    if publish and before is None:
        current = await current_transcript(db, lecture.id)
        has_lines = current is not None and await db.scalar(
            select(TranscriptSegment.id)
            .where(TranscriptSegment.transcript_id == current.id)
            .limit(1)
        )
        if not has_lines:
            raise TranscriptEmptyError()
        lecture.transcript_published_at = now_utc()
        lecture.transcript_published_by = scope.course.principal.id
    elif not publish and before is not None:
        lecture.transcript_published_at = None
        lecture.transcript_published_by = None
    else:
        return TranscriptPublication(published_at=before)
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="transcript.published" if publish else "transcript.unpublished",
        target_type="lecture",
        target_id=lecture.id,
        before={"published": before is not None},
        after={"published": publish},
    )
    await db.commit()
    return TranscriptPublication(published_at=lecture.transcript_published_at)


@router.post("/lectures/{lecture_id}/transcript/publish", operation_id="publishTranscript")
async def publish_transcript(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.TRANSCRIPT_PUBLISH))],
) -> TranscriptPublication:
    """Make the current transcript visible to the course's students."""
    return await _set_published(db, scope, publish=True)


@router.post("/lectures/{lecture_id}/transcript/unpublish", operation_id="unpublishTranscript")
async def unpublish_transcript(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.TRANSCRIPT_PUBLISH))],
) -> TranscriptPublication:
    return await _set_published(db, scope, publish=False)


@router.post(
    "/lectures/{lecture_id}/transcript/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="reprocessTranscript",
)
async def reprocess_transcript(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.TRANSCRIPT_EDIT))],
) -> ProcessingStatus:
    """Transcribe the finished recordings again (e.g. after a failure). Corrections
    are kept: a new final version only becomes current if nothing was corrected."""
    scope.course.require_writable()
    lecture = scope.lecture
    sessions = list(
        await db.scalars(
            select(RecordingSession.status).where(RecordingSession.lecture_id == lecture.id)
        )
    )
    if not sessions or any(s in OPEN_STATUSES for s in sessions):
        raise NothingToProcessError()
    deleted = await db.scalar(
        select(Recording.id)
        .where(Recording.lecture_id == lecture.id, Recording.deleted_at.is_not(None))
        .limit(1)
    )
    if deleted is not None:
        raise AudioDeletedError()
    await enqueue(db, lecture.id, JobKind.FINAL_TRANSCRIPT)
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="transcript.reprocess_requested",
        target_type="lecture",
        target_id=lecture.id,
    )
    await db.commit()
    job = await latest_job(db, lecture.id, JobKind.FINAL_TRANSCRIPT)
    assert job is not None  # noqa: S101 - just enqueued or already pending
    return ProcessingStatus(
        status=job.status,  # type: ignore[arg-type]
        attempts=job.attempts,
        error=job.last_error,
        updated_at=job.updated_at,
    )


@router.get(
    "/audio/{token}",
    operation_id="getRecordingAudio",
    response_class=FileResponse,
    responses={200: {"content": {"audio/wav": {}}}, 206: {"content": {"audio/wav": {}}}},
)
async def recording_audio(token: str, db: DbSession, settings: SettingsDep) -> FileResponse:
    """Stream a recording for playback. The signed token is the authorization (issued
    to course staff by `getTranscript`); Range requests are supported for seeking."""
    recording_id = verify_audio(settings.hash_salt.get_secret_value(), token)
    recording = await db.get(Recording, recording_id) if recording_id is not None else None
    if recording is None or recording.deleted_at is not None:
        raise NotFoundError()
    path = LocalAudioStore(settings.audio_store_dir).local_path(recording.storage_path)
    if not path.is_file():
        raise NotFoundError()
    return FileResponse(
        path,
        media_type="audio/wav",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.delete(
    "/lectures/{lecture_id}/audio",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteLectureAudio",
)
async def delete_lecture_audio(
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.RECORDING_AUDIO_DELETE))],
) -> None:
    """Delete the lecture's recorded audio now, before retention would (ADR 0029).
    Transcripts and materials stay; the lecture can no longer be transcribed again."""
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    open_sessions = await db.scalar(
        select(RecordingSession.id)
        .where(
            RecordingSession.lecture_id == lecture.id,
            RecordingSession.status.in_(OPEN_STATUSES),
        )
        .limit(1)
    )
    job = await latest_job(db, lecture.id, JobKind.FINAL_TRANSCRIPT)
    if open_sessions is not None or (job is not None and job.status in ("pending", "running")):
        raise AudioInUseError()
    recordings = await db.scalars(
        select(Recording).where(Recording.lecture_id == lecture.id, Recording.deleted_at.is_(None))
    )
    store = LocalAudioStore(settings.audio_store_dir)
    for recording in recordings:
        await delete_audio(
            db,
            store,
            recording,
            now=now_utc(),
            actor_id=scope.course.principal.id,
            reason="teacher",
        )
    await db.commit()
