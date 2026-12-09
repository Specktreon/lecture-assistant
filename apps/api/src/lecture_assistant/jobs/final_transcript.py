"""The final-transcript job (blueprint P4, ADRs 0020-0022).

When a lecture's recording ends: join each recording session's 30-second chunks into
one WAV, transcribe it again with the batch ASR (word timings included), and store the
result as a new `final` transcript version. The live version is never changed.
"""

import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.ai.asr import FRAME_BYTES, FRAME_MS
from lecture_assistant.ai.batch import BatchASR
from lecture_assistant.jobs.models import JobKind
from lecture_assistant.jobs.service import JobDeferred, enqueue
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import (
    OPEN_STATUSES,
    AudioChunk,
    Recording,
    RecordingSession,
    RecordingStatus,
)
from lecture_assistant.live.storage import WAV_HEADER_BYTES, AudioStore, assemble_wav
from lecture_assistant.slides.service import slides_for, vocabulary_prompt
from lecture_assistant.transcripts.models import Transcript, TranscriptKind, TranscriptSegment

logger = logging.getLogger(__name__)

BYTES_PER_MS = FRAME_BYTES // FRAME_MS


@dataclass(frozen=True)
class FinalTranscriptResult:
    transcript_id: uuid.UUID | None
    segments: int
    recordings: int
    made_current: bool


async def assemble_recording(
    db: AsyncSession, store: AudioStore, session: RecordingSession
) -> Recording | None:
    """The session's master WAV, built once from its archived chunks. Missing chunks
    become silence so later speech keeps its recorded time."""
    existing = await db.scalar(
        select(Recording).where(Recording.recording_session_id == session.id)
    )
    if existing is not None:
        return existing
    chunks = list(
        await db.scalars(
            select(AudioChunk)
            .where(AudioChunk.session_id == session.id)
            .order_by(AudioChunk.seq_from)
        )
    )
    if not chunks:
        return None
    sources: list[str | int] = []
    expected = 0
    for chunk in chunks:
        if chunk.seq_from > expected:
            sources.append((chunk.seq_from - expected) * FRAME_BYTES)
            logger.warning(
                "recording.chunk_missing",
                extra={"lecture_id": str(session.lecture_id), "frames": chunk.seq_from - expected},
            )
        sources.append(chunk.storage_path)
        expected = chunk.seq_to + 1
    target = f"{session.lecture_id}/{session.id}/master.wav"
    size, checksum = await assemble_wav(store, sources, target)
    recording = Recording(
        lecture_id=session.lecture_id,
        recording_session_id=session.id,
        storage_path=target,
        duration_ms=(size - WAV_HEADER_BYTES) // BYTES_PER_MS,
        size_bytes=size,
        checksum=checksum,
    )
    db.add(recording)
    await db.commit()
    return recording


async def run_final_transcript(
    sessionmaker: async_sessionmaker[AsyncSession],
    store: AudioStore,
    asr: BatchASR,
    lecture_id: uuid.UUID,
) -> FinalTranscriptResult:
    """Build a new final transcript version for the lecture.

    Raises `JobDeferred` while a recording of the lecture is still open."""
    async with sessionmaker() as db:
        open_session = await db.scalar(
            select(RecordingSession.id).where(
                RecordingSession.lecture_id == lecture_id,
                RecordingSession.status.in_(OPEN_STATUSES),
            )
        )
        if open_session is not None:
            raise JobDeferred
        # An upload still in progress is left out; completing it queues a new run.
        sessions = list(
            await db.scalars(
                select(RecordingSession)
                .where(
                    RecordingSession.lecture_id == lecture_id,
                    RecordingSession.status == RecordingStatus.ENDED.value,
                )
                .order_by(RecordingSession.started_at, RecordingSession.id)
            )
        )
        slides = await slides_for(db, lecture_id)
        prompt = vocabulary_prompt(slides.pages) if slides is not None else None
        work: list[tuple[RecordingSession, Recording]] = []
        for session in sessions:
            recording = await assemble_recording(db, store, session)
            if recording is not None and recording.deleted_at is None:
                work.append((session, recording))

    # Recognition runs outside any transaction: it can take as long as the lecture.
    results = []
    for session, recording in work:
        segments = await asr.transcribe(
            store.local_path(recording.storage_path),
            language=session.language,
            duration_ms=recording.duration_ms,
            prompt=prompt,
        )
        results.append((session, segments))

    if not work:
        return FinalTranscriptResult(None, 0, 0, made_current=False)

    async with sessionmaker() as db:
        # Same lock as live transcript creation: versions of one lecture never race.
        await db.execute(select(Lecture.id).where(Lecture.id == lecture_id).with_for_update())
        version = await db.scalar(
            select(func.coalesce(func.max(Transcript.version), 0) + 1).where(
                Transcript.lecture_id == lecture_id,
                Transcript.kind == TranscriptKind.FINAL.value,
            )
        )
        transcript = Transcript(
            lecture_id=lecture_id,
            kind=TranscriptKind.FINAL.value,
            version=int(version or 1),
            model=asr.model,
            is_current=False,
        )
        db.add(transcript)
        await db.flush()
        seq = 0
        for session, segments in results:
            for segment in segments:
                db.add(
                    TranscriptSegment(
                        transcript_id=transcript.id,
                        seq=seq,
                        recording_session_id=session.id,
                        start_ms=segment.start_ms,
                        end_ms=segment.end_ms,
                        text=segment.text,
                        confidence=segment.confidence,
                        words=[
                            {
                                "text": word.text,
                                "start_ms": word.start_ms,
                                "end_ms": word.end_ms,
                                "probability": word.probability,
                            }
                            for word in segment.words
                        ],
                    )
                )
                seq += 1
        made_current = False
        current = await db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id, Transcript.is_current)
        )
        # A teacher's corrections stay current; an empty result never hides the live text.
        if seq > 0 and (current is None or current.kind != TranscriptKind.CORRECTED.value):
            if current is not None:
                current.is_current = False
                await db.flush()
            transcript.is_current = True
            made_current = True
        if made_current:
            # Same transaction: the new current version always gets its translations.
            await enqueue(db, lecture_id, JobKind.TRANSLATE_TRANSCRIPT)
            # And draft study materials, unless a teacher already worked on them.
            await enqueue(db, lecture_id, JobKind.GENERATE_MATERIALS)
        await db.commit()
        return FinalTranscriptResult(transcript.id, seq, len(work), made_current)
