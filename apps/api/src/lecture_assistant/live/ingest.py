"""One recording in the ingest process: frames in, audio archived, sentences out.

Recording and archiving never wait for speech recognition: frames are written to the
spool as they arrive, and a separate task feeds them to the ASR in order. If the ASR
fails, it is reopened from the end of the last final sentence (ADR 0016).
"""

import asyncio
import contextlib
import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.ai.asr import FRAME_MS, AsrEvent, AsrStream, StreamingASR
from lecture_assistant.ai.translate import Translator
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.jobs.models import JobKind
from lecture_assistant.jobs.service import enqueue
from lecture_assistant.live.events import EventBroker
from lecture_assistant.live.models import (
    OPEN_STATUSES,
    AudioChunk,
    RecordingSession,
    RecordingStatus,
)
from lecture_assistant.live.service import live_transcript
from lecture_assistant.live.spool import CHUNK_FRAMES, MAX_SEQ, Spool, chunk_of
from lecture_assistant.live.storage import AudioStore, wav_bytes
from lecture_assistant.live.translation import LiveTranslation
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment

logger = logging.getLogger(__name__)

Send = Callable[[dict[str, Any]], Awaitable[None]]
ASR_BATCH_FRAMES = 10  # feed at most 1 s at a time so partials stay timely
MAX_ASR_BACKOFF = 10.0
SOURCE_STATUS_REFRESH_SECONDS = 15.0
FINAL_TRANSLATION_SECONDS = 30.0


@dataclass
class IngestDeps:
    sessionmaker: async_sessionmaker[AsyncSession]
    store: AudioStore
    asr: StreamingASR
    spool_dir: Path
    drain_seconds: float = 60.0  # at stop, how long recognition may take to catch up
    events: EventBroker | None = None
    publish_timeout_seconds: float = 0.25
    # Live translation (ADR 0025): needs the event broker for the wanted languages.
    translator: Translator | None = None
    sentence_max_ms: int = 8000


@dataclass
class IngestSession:
    session_id: uuid.UUID
    lecture_id: uuid.UUID
    transcript_id: uuid.UUID
    language: str
    started_by: uuid.UUID | None
    started_at: datetime
    status: str
    deps: IngestDeps
    spool: Spool
    sealed: set[int]
    next_segment_seq: int
    last_final_end_ms: int
    capture_gaps: list[dict[str, Any]]
    asr_cursor: int = 0  # next frame to recognise
    send: Send | None = None
    finished: bool = False
    _stream: AsrStream | None = None
    _stream_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _wake: asyncio.Event = field(default_factory=asyncio.Event)
    # Set whenever frames arrive or recognition moves on; waiters re-check and wait again.
    _progress: asyncio.Event = field(default_factory=asyncio.Event)
    _asr_task: asyncio.Task[None] | None = None
    _persisted_last_seq: int = -1
    _gaps_dirty: bool = False
    # At stop, recognise up to here even across lost frames (they read as silence).
    _drain_until: int = -1
    _finish_task: "asyncio.Task[dict[str, Any]] | None" = None
    _event_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _status_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _publish_retry_at: float = 0
    _published_status: str | None = None
    _published_status_at: float = 0
    _source_connected: bool = False
    _asr_reconnecting: bool = False
    _published_capture_gaps: int = 0
    _translation: LiveTranslation | None = None
    final_translation: "asyncio.Task[None] | None" = None

    # --- Loading ---------------------------------------------------------------------

    @classmethod
    async def load(
        cls, session_id: uuid.UUID, deps: IngestDeps, *, allow_ended: bool = False
    ) -> "IngestSession | None":
        """Rebuild the runtime from Postgres and the spool (also after an ingest restart).

        `allow_ended` is for recovery: a recording stopped while the ingest was down
        still has spooled audio to archive."""
        async with deps.sessionmaker() as db:
            row = await db.get(RecordingSession, session_id)
            if row is None or (row.status not in OPEN_STATUSES and not allow_ended):
                return None
            transcript = await live_transcript(db, row.lecture_id)
            await db.commit()
            next_seq = await db.scalar(
                select(func.coalesce(func.max(TranscriptSegment.seq) + 1, 0)).where(
                    TranscriptSegment.transcript_id == transcript.id
                )
            )
            last_end = await db.scalar(
                select(func.coalesce(func.max(TranscriptSegment.end_ms), 0)).where(
                    TranscriptSegment.recording_session_id == session_id
                )
            )
            sealed = set(
                await db.scalars(
                    select(AudioChunk.seq_from).where(AudioChunk.session_id == session_id)
                )
            )
            runtime = cls(
                session_id=session_id,
                lecture_id=row.lecture_id,
                transcript_id=transcript.id,
                language=row.language,
                started_by=row.started_by,
                started_at=row.started_at,
                status=row.status,
                deps=deps,
                spool=await asyncio.to_thread(Spool.open, deps.spool_dir / str(session_id)),
                sealed={seq_from // CHUNK_FRAMES for seq_from in sealed},
                next_segment_seq=int(next_seq or 0),
                last_final_end_ms=int(last_end or 0),
                capture_gaps=[g for g in row.gaps if g.get("kind") == "capture"],
            )
        runtime.asr_cursor = runtime.last_final_end_ms // FRAME_MS
        runtime._persisted_last_seq = runtime.spool.contiguous
        runtime._published_capture_gaps = len(runtime.capture_gaps)
        runtime._asr_task = asyncio.create_task(runtime._asr_loop())
        runtime._wake.set()
        if deps.translator is not None and deps.events is not None:
            runtime._translation = LiveTranslation(
                sessionmaker=deps.sessionmaker,
                translator=deps.translator,
                events=deps.events,
                publish=runtime.publish,
                lecture_id=runtime.lecture_id,
                session_id=runtime.session_id,
                transcript_id=runtime.transcript_id,
                source=runtime.language,
                max_ms=deps.sentence_max_ms,
            )
            if runtime.status in OPEN_STATUSES:
                runtime._translation.start()
        return runtime

    # --- Frames --------------------------------------------------------------------

    async def add_frame(self, seq: int, pcm: bytes) -> None:
        if self.finished:
            return
        if self.spool.write(seq, pcm):
            self._wake.set()
            self._progress.set()
            await self._seal_complete_chunks()

    async def _seal_complete_chunks(self) -> None:
        last_complete = (self.spool.contiguous + 1) // CHUNK_FRAMES - 1
        for index in range(last_complete + 1):
            if index not in self.sealed:
                await self._seal(index, (index + 1) * CHUNK_FRAMES - 1)

    async def _seal(self, index: int, seq_to: int) -> None:
        seq_from = index * CHUNK_FRAMES
        pcm, missing = await asyncio.to_thread(self.spool.read, seq_from, seq_to)
        data = wav_bytes(pcm)
        path = f"{self.lecture_id}/{self.session_id}/{seq_from:07d}.wav"
        await self.deps.store.put(path, data)
        async with self.deps.sessionmaker() as db:
            await db.execute(
                insert(AudioChunk)
                .values(
                    session_id=self.session_id,
                    seq_from=seq_from,
                    seq_to=seq_to,
                    start_ms=seq_from * FRAME_MS,
                    storage_path=path,
                    checksum=hashlib.sha256(data).hexdigest(),
                    missing_frames=missing,
                )
                .on_conflict_do_nothing(index_elements=["session_id", "seq_from"])
            )
            await db.commit()
        self.sealed.add(index)
        self._drop_recognised_chunks()

    def _drop_recognised_chunks(self) -> None:
        """Delete spooled chunks that are archived and whose sentences are all kept.

        Recognition restarts from the end of the last final sentence, so only chunks
        before that point are safe to delete."""
        safe = min(self.asr_cursor, self.last_final_end_ms // FRAME_MS)
        for index in list(self.sealed):
            if (index + 1) * CHUNK_FRAMES <= safe:
                self.spool.drop_chunk(index)

    def record_capture_gap(self, from_ms: int, to_ms: int) -> None:
        if 0 <= from_ms < to_ms <= MAX_SEQ * FRAME_MS:
            self.capture_gaps.append({"from_ms": from_ms, "to_ms": to_ms, "kind": "capture"})
            self._gaps_dirty = True

    async def _until(self, done: Callable[[], bool], seconds: float) -> None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                while not done():
                    self._progress.clear()
                    await self._progress.wait()

    async def wait_for_frames(self, last_seq: int, seconds: float) -> None:
        """Give resent frames up to `seconds` to fill the audio up to last_seq."""
        await self._until(lambda: self.spool.contiguous >= last_seq, seconds)

    # --- Recognition ---------------------------------------------------------------

    def _open_stream(self) -> AsrStream:
        return self.deps.asr.open(language=self.language, offset_ms=self.asr_cursor * FRAME_MS)

    async def _asr_loop(self) -> None:
        backoff = 1.0
        while True:
            await self._wake.wait()
            self._wake.clear()
            try:
                await self._recognise_available()
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("asr.failed", extra={"recording_session_id": str(self.session_id)})
                self._asr_reconnecting = True
                await self.publish_status()
                await self._notify({"type": "warning", "code": "asr_reconnecting"})
                async with self._stream_lock:
                    if self._stream is not None:
                        with contextlib.suppress(Exception):
                            await self._stream.aclose()
                    self._stream = None
                    # Re-recognise from the end of the last sentence we kept.
                    self.asr_cursor = self.last_final_end_ms // FRAME_MS
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_ASR_BACKOFF)
                self._wake.set()

    async def _recognise_available(self) -> None:
        while self.asr_cursor <= self._recognisable():
            async with self._stream_lock:
                if self._stream is None:
                    self._stream = self._open_stream()
                start = self.asr_cursor
                chunk_end = (chunk_of(start) + 1) * CHUNK_FRAMES - 1
                end = min(self._recognisable(), chunk_end, start + ASR_BATCH_FRAMES - 1)
                pcm, _missing = await asyncio.to_thread(self.spool.read, start, end)
                events = await self._stream.feed(pcm)
                if self._asr_reconnecting:
                    self._asr_reconnecting = False
                    await self.publish_status()
                # The cursor promises that these frames' finals are committed.
                # Stop/pause must not flush or cancel a feed while its database
                # transaction is still in flight.
                await self._handle(events)
                self.asr_cursor = end + 1
            # Only now: a waiting stop must not cancel us while sentences are being saved.
            self._progress.set()
        self._drop_recognised_chunks()

    def _recognisable(self) -> int:
        return max(self.spool.contiguous, self._drain_until)

    async def flush_asr(self) -> None:
        async with self._stream_lock:
            events = await self._stream.flush() if self._stream is not None else []
        await self._handle(events)

    async def _handle(self, events: list[AsrEvent]) -> None:
        for event in events:
            if not event.text.strip():
                continue
            if not event.final:
                await self.publish(
                    "segment.partial",
                    {
                        "pid": f"{self.session_id}:{event.start_ms}",
                        "text": event.text,
                        "start_ms": event.start_ms,
                    },
                )
                await self._notify(
                    {"type": "partial", "text": event.text, "start_ms": event.start_ms}
                )
                continue
            async with self.deps.sessionmaker() as db:
                # An API stop permits a new recording while the old ASR drains.
                # Both write the same lecture transcript: allocate under its lock,
                # rather than trusting a sequence cached when this runtime loaded.
                await db.execute(
                    select(Transcript.id)
                    .where(Transcript.id == self.transcript_id)
                    .with_for_update()
                )
                existing = await db.scalar(
                    select(TranscriptSegment).where(
                        TranscriptSegment.transcript_id == self.transcript_id,
                        TranscriptSegment.recording_session_id == self.session_id,
                        TranscriptSegment.start_ms == event.start_ms,
                        TranscriptSegment.end_ms == event.end_ms,
                    )
                )
                # Retrying after a lost commit response must keep the original
                # sequence too; finalized audio intervals are immutable.
                seq = existing.seq if existing is not None else None
                text = existing.text if existing is not None else event.text.strip()
                if seq is None:
                    seq = int(
                        await db.scalar(
                            select(func.coalesce(func.max(TranscriptSegment.seq) + 1, 0)).where(
                                TranscriptSegment.transcript_id == self.transcript_id
                            )
                        )
                        or 0
                    )
                    await db.execute(
                        insert(TranscriptSegment).values(
                            transcript_id=self.transcript_id,
                            seq=seq,
                            recording_session_id=self.session_id,
                            start_ms=event.start_ms,
                            end_ms=event.end_ms,
                            text=text,
                            confidence=event.confidence,
                        )
                    )
                await db.commit()
            self.next_segment_seq = max(self.next_segment_seq, seq + 1)
            self.last_final_end_ms = max(self.last_final_end_ms, event.end_ms)
            if self._translation is not None:
                self._translation.wake()
            if existing is None:
                await self.publish(
                    "segment.final",
                    {
                        "recording_session_id": str(self.session_id),
                        "seq": seq,
                        "text": text,
                        "start_ms": event.start_ms,
                        "end_ms": event.end_ms,
                    },
                )
            await self._notify(
                {
                    "type": "final",
                    "seq": seq,
                    "text": text,
                    "start_ms": event.start_ms,
                    "end_ms": event.end_ms,
                }
            )

    async def _notify(self, message: dict[str, Any]) -> None:
        if self.send is None:
            return
        with contextlib.suppress(Exception):  # the phone may have just disconnected
            await self.send(message)

    async def publish(self, event: str, data: dict[str, Any]) -> bool:
        """Best effort fan-out. A Redis outage never holds up the audio archive.

        A short timeout and cooldown bound failure cost even for a long list of
        gaps. Durable finals/gaps remain recoverable in the API's DB snapshots.
        """
        if self.deps.events is None:
            return False
        async with self._event_lock:
            loop = asyncio.get_running_loop()
            if loop.time() < self._publish_retry_at:
                return False
            try:
                async with asyncio.timeout(self.deps.publish_timeout_seconds):
                    await self.deps.events.append(
                        self.lecture_id, event, {"session_id": str(self.session_id), **data}
                    )
            except Exception:
                self._publish_retry_at = loop.time() + 5
                # Never include exception strings: providers may echo transcript text.
                logger.warning(
                    "live.publish_unavailable", extra={"recording_session_id": str(self.session_id)}
                )
                return False
            else:
                return True

    async def publish_status(self) -> None:
        async with self._status_lock:
            status = self.status
            if status == RecordingStatus.LIVE.value and (
                not self._source_connected or self._asr_reconnecting
            ):
                status = "reconnecting_source"
            now = asyncio.get_running_loop().time()
            if (
                status == self._published_status
                and now - self._published_status_at < SOURCE_STATUS_REFRESH_SECONDS
            ):
                return
            if await self.publish(
                "status",
                {
                    "status": status,
                    "session_started_us": int(self.started_at.timestamp() * 1_000_000),
                },
            ):
                self._published_status = status
                self._published_status_at = now

    async def source_connected(self, connected: bool) -> None:
        self._source_connected = connected
        await self.publish_status()

    # --- Status ----------------------------------------------------------------------

    async def tick(self) -> str:
        """Once a second: save progress, pick up pause/stop done through the API."""
        async with self.deps.sessionmaker() as db:
            row = await db.get(RecordingSession, self.session_id)
            if row is None:
                return RecordingStatus.ENDED.value
            if self.spool.contiguous != self._persisted_last_seq or self._gaps_dirty:
                row.last_seq = self.spool.contiguous
                if self._gaps_dirty:
                    row.gaps = list(self.capture_gaps)
                await db.commit()
                self._persisted_last_seq = self.spool.contiguous
                self._gaps_dirty = False
            status = row.status
        if status != self.status:
            previous, self.status = self.status, status
            if status == RecordingStatus.PAUSED.value and previous == RecordingStatus.LIVE.value:
                await self.flush_asr()
            await self._notify({"type": "status", "status": status})
        if status != RecordingStatus.ENDED.value:
            await self.publish_status()
        # Capture gap metadata is committed above before it is sent to students.
        while self._published_capture_gaps < len(self.capture_gaps):
            gap = self.capture_gaps[self._published_capture_gaps]
            if not await self.publish("gap", gap):
                break
            self._published_capture_gaps += 1
        return status

    async def finish(self, last_seq: int | None, *, via_recorder: bool) -> dict[str, Any]:
        """Archive everything, finish recognition, close the recording. Safe to call
        twice (the recorder and the API stop can race): both get the same result."""
        if last_seq is not None and not -1 <= last_seq < MAX_SEQ:
            raise ValueError("bad last frame")
        if self._finish_task is None:
            self.finished = True
            self._finish_task = asyncio.create_task(self._finish(last_seq, via_recorder))
        return await asyncio.shield(self._finish_task)

    async def _finish(self, last_seq: int | None, via_recorder: bool) -> dict[str, Any]:
        # The recorder says how far it recorded; otherwise trust what arrived.
        last = max(self.spool.received, default=-1)
        if last_seq is not None:
            last = max(last, last_seq)
        # Let recognition catch up with all the audio, then end the last sentence.
        self._drain_until = last
        self._wake.set()
        await self._until(lambda: self.asr_cursor > last, self.deps.drain_seconds)
        if self._asr_task is not None:
            self._asr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._asr_task
        with contextlib.suppress(Exception):
            await self.flush_asr()
        async with self._stream_lock:
            if self._stream is not None:
                await self._stream.aclose()
                self._stream = None
        if last >= 0:
            for index in range(chunk_of(last) + 1):
                if index not in self.sealed:
                    await self._seal(index, min((index + 1) * CHUNK_FRAMES - 1, last))
        network_gaps = [
            {"from_ms": a * FRAME_MS, "to_ms": (b + 1) * FRAME_MS, "kind": "network"}
            for a, b in self.spool.missing_ranges(last)
        ]
        gaps = network_gaps + self.capture_gaps
        duration_ms = (last + 1) * FRAME_MS
        async with self.deps.sessionmaker() as db:
            row = await db.get(RecordingSession, self.session_id)
            if row is not None:
                before = row.status
                row.status = RecordingStatus.ENDED.value
                row.ended_at = row.ended_at or now_utc()
                row.last_seq = last
                row.duration_ms = duration_ms
                row.gaps = gaps
                row.ticket_hash = None
                row.ticket_expires_at = None
                # The final transcript is built once the audio is archived (ADR 0020).
                await enqueue(db, self.lecture_id, JobKind.FINAL_TRANSCRIPT)
                if via_recorder and before != RecordingStatus.ENDED.value:
                    record_audit(
                        db,
                        actor_id=self.started_by,
                        action="recording.stopped",
                        target_type="lecture",
                        target_id=self.lecture_id,
                        before={"session_id": str(self.session_id), "status": before},
                        after={
                            "session_id": str(self.session_id),
                            "status": "ended",
                            "via": "recorder",
                        },
                    )
                await db.commit()
        await asyncio.to_thread(self.spool.destroy)
        self.status = RecordingStatus.ENDED.value
        for gap in network_gaps + self.capture_gaps[self._published_capture_gaps :]:
            if not await self.publish("gap", gap):
                break
        await self.publish_status()
        if self._translation is not None:
            # The last sentence is complete now. The recorder does not wait for it.
            self.final_translation = asyncio.create_task(
                self._translation.finish(FINAL_TRANSLATION_SECONDS)
            )
        return {"type": "stopped", "duration_ms": duration_ms, "gaps": gaps}

    async def close(self) -> None:
        """Stop background work without ending the recording (process shutdown)."""
        if self._translation is not None:
            await self._translation.stop()
        if self.final_translation is not None:
            self.final_translation.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.final_translation
        if self._asr_task is not None:
            self._asr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._asr_task
        async with self._stream_lock:
            if self._stream is not None:
                with contextlib.suppress(Exception):
                    await self._stream.aclose()
                self._stream = None
        self.spool.close()
