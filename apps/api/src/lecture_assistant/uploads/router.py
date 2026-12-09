"""Uploading an existing recording (ADR 0030).

The browser decodes the file (mp3, m4a, wav, ...) and sends 16 kHz mono PCM16 in
numbered 30-second pieces, the same pieces the live recorder archives. Pieces can be
resent, so an interrupted upload resumes. Completing the upload ends the session and
queues the final transcript; from there everything works as after a live lecture.
"""

import hashlib
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from lecture_assistant.ai.asr import FRAME_BYTES, FRAME_MS
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.deps import DbSession, SettingsDep
from lecture_assistant.core.errors import AppError, NotFoundError
from lecture_assistant.jobs.models import JobKind
from lecture_assistant.jobs.service import enqueue
from lecture_assistant.lectures.models import LectureStatus
from lecture_assistant.lectures.router import LectureArchivedError
from lecture_assistant.lectures.service import LectureScope, lecture_scope
from lecture_assistant.live.models import (
    OPEN_STATUSES,
    AudioChunk,
    RecordingSession,
    RecordingStatus,
)
from lecture_assistant.live.router import RecordingInProgressError
from lecture_assistant.live.spool import CHUNK_FRAMES
from lecture_assistant.live.storage import LocalAudioStore, wav_bytes
from lecture_assistant.policy import Action
from lecture_assistant.uploads.body import read_limited
from lecture_assistant.uploads.schemas import (
    MAX_CHUNKS,
    CompleteUploadRequest,
    StartUploadRequest,
    UploadOut,
)

router = APIRouter(prefix="/api/v1", tags=["uploads"])

CHUNK_BYTES = CHUNK_FRAMES * FRAME_BYTES
UPLOAD_PROVIDER = "upload"


class InvalidChunkError(AppError):
    status = 422
    code = "invalid-chunk"
    title = "This piece of audio is not valid"


class IncompleteUploadError(AppError):
    status = 409
    code = "upload-incomplete"
    title = "Some pieces of the recording are missing"


async def _received(db: DbSession, session_id: uuid.UUID) -> list[int]:
    starts = await db.scalars(
        select(AudioChunk.seq_from)
        .where(AudioChunk.session_id == session_id)
        .order_by(AudioChunk.seq_from)
    )
    return [start // CHUNK_FRAMES for start in starts]


async def _uploading(db: DbSession, scope: LectureScope, session_id: uuid.UUID) -> RecordingSession:
    session = await db.scalar(
        select(RecordingSession).where(
            RecordingSession.id == session_id,
            RecordingSession.lecture_id == scope.lecture.id,
            RecordingSession.status == RecordingStatus.UPLOADING.value,
        )
    )
    if session is None:
        raise NotFoundError()
    return session


@router.post(
    "/lectures/{lecture_id}/uploads",
    status_code=status.HTTP_201_CREATED,
    operation_id="startUpload",
)
async def start_upload(
    body: StartUploadRequest,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_RECORD))],
) -> UploadOut:
    """Start uploading a recording, or resume the unfinished upload of this lecture."""
    del body  # consent is required by the schema
    scope.course.require_writable()
    lecture = scope.lecture
    if lecture.status == LectureStatus.ARCHIVED.value:
        raise LectureArchivedError()
    sessions = list(
        await db.scalars(
            select(RecordingSession).where(
                RecordingSession.lecture_id == lecture.id,
                RecordingSession.status.in_((*OPEN_STATUSES, RecordingStatus.UPLOADING.value)),
            )
        )
    )
    if any(s.status in OPEN_STATUSES for s in sessions):
        raise RecordingInProgressError()
    if sessions:
        return UploadOut(session_id=sessions[0].id, received=await _received(db, sessions[0].id))
    session = RecordingSession(
        lecture_id=lecture.id,
        started_by=scope.course.principal.id,
        status=RecordingStatus.UPLOADING.value,
        consent_confirmed_at=now_utc(),
        asr_provider=UPLOAD_PROVIDER,
        language=lecture.source_language,
        device_info={"source": "upload"},
        gaps=[],
    )
    db.add(session)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise RecordingInProgressError() from exc
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="recording.upload_started",
        target_type="lecture",
        target_id=lecture.id,
        after={"session_id": str(session.id), "consent_confirmed": True},
    )
    await db.commit()
    return UploadOut(session_id=session.id)


@router.put(
    "/lectures/{lecture_id}/uploads/{session_id}/chunks/{index}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="uploadChunk",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_chunk(
    session_id: uuid.UUID,
    index: int,
    request: Request,
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_RECORD))],
) -> None:
    """Store piece `index`: up to 30 s of 16 kHz mono little-endian PCM16, no header.
    Every piece but the last is exactly 30 s. Sending a piece again replaces it."""
    if not 0 <= index < MAX_CHUNKS:
        raise InvalidChunkError()
    session = await _uploading(db, scope, session_id)
    pcm = await read_limited(request, CHUNK_BYTES)
    if not pcm or len(pcm) % 2:
        raise InvalidChunkError()
    if len(pcm) % FRAME_BYTES:  # keep whole 100 ms frames, as the recorder does
        pcm += bytes(FRAME_BYTES - len(pcm) % FRAME_BYTES)
    seq_from = index * CHUNK_FRAMES
    seq_to = seq_from + len(pcm) // FRAME_BYTES - 1
    data = wav_bytes(pcm)
    path = f"{session.lecture_id}/{session.id}/{seq_from:07d}.wav"
    await LocalAudioStore(settings.audio_store_dir).put(path, data)
    values = {
        "seq_to": seq_to,
        "start_ms": seq_from * FRAME_MS,
        "storage_path": path,
        "checksum": hashlib.sha256(data).hexdigest(),
        "missing_frames": 0,
    }
    await db.execute(
        insert(AudioChunk)
        .values(session_id=session.id, seq_from=seq_from, **values)
        .on_conflict_do_update(index_elements=["session_id", "seq_from"], set_=values)
    )
    await db.commit()


@router.post(
    "/lectures/{lecture_id}/uploads/{session_id}/complete",
    operation_id="completeUpload",
)
async def complete_upload(
    session_id: uuid.UUID,
    body: CompleteUploadRequest,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_RECORD))],
) -> UploadOut:
    """Finish the upload: pieces 0..chunks-1 must all be there. Queues the final
    transcript, then translation and study materials, as after a live lecture."""
    session = await _uploading(db, scope, session_id)
    chunks = list(
        await db.scalars(
            select(AudioChunk)
            .where(AudioChunk.session_id == session.id)
            .order_by(AudioChunk.seq_from)
        )
    )
    starts = [chunk.seq_from // CHUNK_FRAMES for chunk in chunks]
    full = all(c.seq_to - c.seq_from + 1 == CHUNK_FRAMES for c in chunks[:-1])
    if starts != list(range(body.chunks)) or not full:
        raise IncompleteUploadError()
    last = chunks[-1].seq_to
    session.status = RecordingStatus.ENDED.value
    session.ended_at = now_utc()
    session.last_seq = last
    session.duration_ms = (last + 1) * FRAME_MS
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="recording.uploaded",
        target_type="lecture",
        target_id=scope.lecture.id,
        after={"session_id": str(session.id), "duration_ms": session.duration_ms},
    )
    await enqueue(db, scope.lecture.id, JobKind.FINAL_TRANSCRIPT)
    await db.commit()
    return UploadOut(session_id=session.id, received=starts)


@router.delete(
    "/lectures/{lecture_id}/uploads/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="cancelUpload",
)
async def cancel_upload(
    session_id: uuid.UUID,
    db: DbSession,
    settings: SettingsDep,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_RECORD))],
) -> None:
    """Abandon an unfinished upload and delete what was sent."""
    session = await _uploading(db, scope, session_id)
    await db.execute(delete(AudioChunk).where(AudioChunk.session_id == session.id))
    await db.delete(session)
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="recording.upload_cancelled",
        target_type="lecture",
        target_id=scope.lecture.id,
        after={"session_id": str(session_id)},
    )
    await db.commit()
    await LocalAudioStore(settings.audio_store_dir).remove_tree(f"{scope.lecture.id}/{session_id}")
