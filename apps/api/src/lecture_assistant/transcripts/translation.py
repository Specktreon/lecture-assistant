"""Translation units: reading them, and translating a whole transcript (ADR 0025).

Every sentence is translated once per language and stored in `translation_units`;
all students reading that language share it. Live sentences are translated by the
ingest (see `live/translation.py`); the current transcript after the lecture, and
after each teacher correction, by the `translate_transcript` job here.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.ai.translate import (
    PROMPT_VERSION,
    TranslationError,
    Translator,
    same_language,
)
from lecture_assistant.core.models import Language
from lecture_assistant.jobs.service import JobDeferred
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import OPEN_STATUSES, RecordingSession
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment, TranslationUnit
from lecture_assistant.transcripts.schemas import TranslationOut
from lecture_assistant.transcripts.sentences import Sentence, assemble

logger = logging.getLogger(__name__)

CONTEXT_SENTENCES = 2


async def target_languages(db: AsyncSession, source: str) -> list[str]:
    """Languages students can read, other than the one spoken."""
    codes = await db.scalars(
        select(Language.code).where(Language.enabled_for_live).order_by(Language.code)
    )
    return [code for code in codes if not same_language(code, source)]


async def readable_language(db: AsyncSession, code: str) -> bool:
    return (
        await db.scalar(
            select(Language.code).where(Language.code == code, Language.enabled_for_live)
        )
    ) is not None


async def units_for(
    db: AsyncSession, transcript_id: uuid.UUID, language: str, seq_from: int, seq_to: int
) -> list[TranslationOut]:
    """Units of one language overlapping lines `seq_from..seq_to`."""
    rows = await db.scalars(
        select(TranslationUnit)
        .where(
            TranslationUnit.transcript_id == transcript_id,
            TranslationUnit.language == language,
            TranslationUnit.seq_to >= seq_from,
            TranslationUnit.seq_from <= seq_to,
        )
        .order_by(TranslationUnit.seq_from)
    )
    return [
        TranslationOut(seq_from=u.seq_from, seq_to=u.seq_to, lang=u.language, text=u.text)
        for u in rows
    ]


def context_for(sentences: Sequence[Sentence], index: int) -> list[str]:
    return [s.text for s in sentences[max(0, index - CONTEXT_SENTENCES) : index]]


async def copy_units(db: AsyncSession, source_id: uuid.UUID, target_id: uuid.UUID) -> None:
    """Give a new corrected copy the translations of the version it was copied from."""
    rows = list(
        await db.scalars(select(TranslationUnit).where(TranslationUnit.transcript_id == source_id))
    )
    for unit in rows:
        db.add(
            TranslationUnit(
                transcript_id=target_id,
                language=unit.language,
                seq_from=unit.seq_from,
                seq_to=unit.seq_to,
                text=unit.text,
                model=unit.model,
                prompt_version=unit.prompt_version,
            )
        )


async def drop_units_over(db: AsyncSession, transcript_id: uuid.UUID, seq: int) -> None:
    """A corrected line invalidates the translations of its sentence."""
    await db.execute(
        delete(TranslationUnit).where(
            TranslationUnit.transcript_id == transcript_id,
            TranslationUnit.seq_from <= seq,
            TranslationUnit.seq_to >= seq,
        )
    )


class TranslationIncompleteError(Exception):
    """Some sentences could not be translated; the job retries only those."""


@dataclass(frozen=True)
class TranslateResult:
    transcript_id: uuid.UUID | None
    translated: int
    removed: int


async def translate_transcript(
    sessionmaker: async_sessionmaker[AsyncSession],
    translator: Translator,
    lecture_id: uuid.UUID,
    *,
    max_ms: int,
) -> TranslateResult:
    """Fill every missing unit of the current transcript, in every readable language.

    Idempotent: units that no longer match a sentence (after a correction changed the
    punctuation) are removed, existing ones are kept. Raises `JobDeferred` while the
    lecture is being recorded (the live pass translates then). A sentence the model
    fails to translate is skipped, so one bad answer never blocks the rest of the
    lecture; `TranslationIncompleteError` at the end makes the job retry the gaps."""
    async with sessionmaker() as db:
        if await db.scalar(
            select(RecordingSession.id).where(
                RecordingSession.lecture_id == lecture_id,
                RecordingSession.status.in_(OPEN_STATUSES),
            )
        ):
            raise JobDeferred
        lecture = await db.get(Lecture, lecture_id)
        transcript = await db.scalar(
            select(Transcript).where(Transcript.lecture_id == lecture_id, Transcript.is_current)
        )
        if lecture is None or transcript is None:
            return TranslateResult(None, 0, 0)
        source = lecture.source_language
        targets = await target_languages(db, source)
        lines = list(
            await db.scalars(
                select(TranscriptSegment)
                .where(TranscriptSegment.transcript_id == transcript.id)
                .order_by(TranscriptSegment.seq)
            )
        )
        sentences = assemble(lines, max_ms=max_ms, complete=True)
        ranges = {(s.seq_from, s.seq_to) for s in sentences}
        existing = list(
            await db.execute(
                select(
                    TranslationUnit.id,
                    TranslationUnit.language,
                    TranslationUnit.seq_from,
                    TranslationUnit.seq_to,
                ).where(TranslationUnit.transcript_id == transcript.id)
            )
        )
        stale = [row.id for row in existing if (row.seq_from, row.seq_to) not in ranges]
        if stale:
            await db.execute(delete(TranslationUnit).where(TranslationUnit.id.in_(stale)))
            await db.commit()
        done = {
            (row.language, row.seq_from) for row in existing if (row.seq_from, row.seq_to) in ranges
        }
        transcript_id = transcript.id

    translated = 0
    failed = 0
    for language in targets:
        for index, sentence in enumerate(sentences):
            if (language, sentence.seq_from) in done:
                continue
            try:
                text = await translator.translate(
                    sentence.text,
                    source=source,
                    target=language,
                    context=context_for(sentences, index),
                )
            except TranslationError as exc:
                failed += 1
                logger.warning(
                    "translation.sentence_failed", extra={"language": language, "error": str(exc)}
                )
                continue
            async with sessionmaker() as db:
                await store_unit(
                    db, transcript_id, language, sentence, text=text, model=translator.model
                )
                await db.commit()
            translated += 1
    logger.info(
        "translation.transcript_done",
        extra={
            "translated": translated,
            "failed": failed,
            "removed": len(stale),
            "languages": len(targets),
        },
    )
    if failed:
        raise TranslationIncompleteError(f"{failed} sentences")
    return TranslateResult(transcript_id, translated, len(stale))


async def store_unit(
    db: AsyncSession,
    transcript_id: uuid.UUID,
    language: str,
    sentence: Sentence,
    *,
    text: str,
    model: str,
) -> bool:
    """Insert one unit unless that sentence start already has one. True if inserted."""
    result = await db.execute(
        insert(TranslationUnit)
        .values(
            transcript_id=transcript_id,
            language=language,
            seq_from=sentence.seq_from,
            seq_to=sentence.seq_to,
            text=text,
            model=model,
            prompt_version=PROMPT_VERSION,
        )
        .on_conflict_do_nothing(index_elements=["transcript_id", "seq_from", "language"])
        .returning(TranslationUnit.id)
    )
    return result.scalar() is not None
