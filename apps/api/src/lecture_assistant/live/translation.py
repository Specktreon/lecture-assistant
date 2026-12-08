"""Live translation inside the ingest, next to recognition (ADR 0025).

After each committed final line, whole sentences of the recording are translated into
the languages students are reading right now, once per language, stored as
translation units and published as `translation` events. It runs in its own task and
never holds up recording or archiving. A sentence that still fails after three tries
is announced as `translation.failed`; the post-lecture job translates it later.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.ai.translate import TranslationError, Translator
from lecture_assistant.live.events import EventBroker
from lecture_assistant.transcripts.models import TranscriptSegment, TranslationUnit
from lecture_assistant.transcripts.sentences import Sentence, assemble
from lecture_assistant.transcripts.translation import context_for, store_unit, target_languages

logger = logging.getLogger(__name__)

Publish = Callable[[str, dict[str, Any]], Awaitable[bool]]

RECENT_SENTENCES = 30  # older untranslated sentences are left to the post-lecture job
WINDOW_LINES = 80  # lines looked at around the newest one
POLL_SECONDS = 2.0  # also notices a newly chosen language without a new line
RETRY_DELAYS = (0.5, 1.5, 3.0)  # three tries within about 10 s (blueprint section 7.4)
LANGUAGES_TIMEOUT = 0.5


@dataclass
class LiveTranslation:
    sessionmaker: async_sessionmaker[AsyncSession]
    translator: Translator
    events: EventBroker
    publish: Publish
    lecture_id: uuid.UUID
    session_id: uuid.UUID
    transcript_id: uuid.UUID
    source: str
    max_ms: int
    complete: bool = False
    failed: set[tuple[str, int]] = field(default_factory=set)
    _wake: asyncio.Event = field(default_factory=asyncio.Event)
    _task: "asyncio.Task[None] | None" = None
    _pass_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop())

    def wake(self) -> None:
        self._wake.set()

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def finish(self, seconds: float) -> None:
        """The recording ended: translate the last, unfinished sentence too (bounded)."""
        await self.stop()
        self.complete = True
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(seconds):
                await self.run_once()

    async def _loop(self) -> None:
        while True:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(POLL_SECONDS):
                    await self._wake.wait()
            self._wake.clear()
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("live.translation_pass_failed")

    async def wanted(self) -> set[str]:
        try:
            async with asyncio.timeout(LANGUAGES_TIMEOUT):
                return await self.events.wanted_languages(self.lecture_id)
        except Exception:
            return set()  # Redis down: no live translation; the batch pass catches up

    async def run_once(self) -> int:
        """One pass over recent sentences. Returns how many units were stored."""
        async with self._pass_lock:
            wanted = await self.wanted()
            if not wanted:
                return 0
            async with self.sessionmaker() as db:
                targets = sorted(set(await target_languages(db, self.source)) & wanted)
                if not targets:
                    return 0
                sentences, done = await self._recent(db, targets)
            stored = 0
            for index, sentence in enumerate(sentences):
                for language in targets:
                    key = (language, sentence.seq_from)
                    if key in done or key in self.failed:
                        continue
                    if await self._translate(sentences, index, language):
                        stored += 1
            return stored

    async def _recent(
        self, db: AsyncSession, targets: list[str]
    ) -> tuple[list[Sentence], set[tuple[str, int]]]:
        newest = await db.scalar(
            select(func.max(TranscriptSegment.seq)).where(
                TranscriptSegment.transcript_id == self.transcript_id,
                TranscriptSegment.recording_session_id == self.session_id,
            )
        )
        if newest is None:
            return [], set()
        # Start the window where a stored sentence ended, so boundaries never shift.
        anchor = await db.scalar(
            select(func.max(TranslationUnit.seq_to)).where(
                TranslationUnit.transcript_id == self.transcript_id,
                TranslationUnit.seq_to < newest - WINDOW_LINES,
            )
        )
        lines = list(
            await db.scalars(
                select(TranscriptSegment)
                .where(
                    TranscriptSegment.transcript_id == self.transcript_id,
                    TranscriptSegment.recording_session_id == self.session_id,
                    TranscriptSegment.seq > (anchor if anchor is not None else -1),
                )
                .order_by(TranscriptSegment.seq)
            )
        )
        if not lines:
            return [], set()
        units = list(
            await db.execute(
                select(
                    TranslationUnit.language, TranslationUnit.seq_from, TranslationUnit.seq_to
                ).where(
                    TranslationUnit.transcript_id == self.transcript_id,
                    TranslationUnit.seq_from >= lines[0].seq,
                )
            )
        )
        sentences = assemble(
            lines,
            max_ms=self.max_ms,
            complete=self.complete,
            forced_ends={unit.seq_to for unit in units},
        )
        done = {(unit.language, unit.seq_from) for unit in units if unit.language in targets}
        return sentences[-RECENT_SENTENCES:], done

    async def _translate(self, sentences: list[Sentence], index: int, language: str) -> bool:
        sentence = sentences[index]
        text: str | None = None
        for attempt, pause in enumerate((0.0, *RETRY_DELAYS)):
            if pause:
                await asyncio.sleep(pause)
            try:
                text = await self.translator.translate(
                    sentence.text,
                    source=self.source,
                    target=language,
                    context=context_for(sentences, index),
                )
                break
            except TranslationError as exc:
                logger.warning(
                    "live.translation_retry",
                    extra={"language": language, "attempt": attempt + 1, "error": str(exc)},
                )
        bounds = {"seq_from": sentence.seq_from, "seq_to": sentence.seq_to, "lang": language}
        if text is None:
            self.failed.add((language, sentence.seq_from))
            await self.publish("translation.failed", bounds)
            return False
        async with self.sessionmaker() as db:
            inserted = await store_unit(
                db,
                self.transcript_id,
                language,
                sentence,
                text=text,
                model=self.translator.model,
            )
            await db.commit()
        if inserted:
            await self.publish("translation", {**bounds, "text": text})
        return inserted
