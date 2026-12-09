"""Generate a lecture's notes, summary and flashcards (blueprint P6, ADR 0026).

The current transcript is given to the model as numbered lines (`[S0142 12:31] ...`).
Outline per window of lines, then notes and flashcards per section, each item citing the
lines it comes from; items without a valid citation are dropped. The summary is written
from the finished notes. A second pass checks every item against its cited lines and
labels it supported, partial or unsupported; flagged items wait for the teacher.
"""

import logging
import re
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lecture_assistant.ai.llm import LLMClient, LLMError, Task, Usage
from lecture_assistant.ai.translate import LANGUAGE_NAMES, base_language
from lecture_assistant.analytics.service import now_utc
from lecture_assistant.jobs.service import JobDeferred
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import OPEN_STATUSES, RecordingSession
from lecture_assistant.materials.models import (
    CardStatus,
    Flashcard,
    GenerationRun,
    Material,
    MaterialKind,
    MaterialVersion,
)
from lecture_assistant.materials.schemas import (
    Block,
    Checked,
    NotesContent,
    Section,
    SummaryContent,
)
from lecture_assistant.slides.service import relevant_pages, slide_context, slides_for
from lecture_assistant.transcripts.models import TranscriptSegment
from lecture_assistant.transcripts.service import current_transcript, lock_lecture

logger = logging.getLogger(__name__)

PROMPT_VERSION = "m3"  # m3: slides as context (ADR 0030)
OUTLINE_WINDOW = 200  # lines per outline request, so any lecture fits the context
MAX_SECTION_LINES = 60
MAX_CARDS_PER_SECTION = 3
TRIES = 3
KINDS = {"definition", "explanation", "example", "formula", "key_point", "relationship"}
VERDICTS = {"supported", "partial", "unsupported"}
NO_ANSWER = "The fact check gave no answer for this item."


@dataclass(frozen=True)
class Line:
    seq: int
    start_ms: int
    text: str


@dataclass
class Draft:
    """A generated section before it is stored."""

    title: str
    lines: list[Line]
    blocks: list[Block]
    cards: list[dict[str, Any]]


@dataclass(frozen=True)
class GenerateResult:
    run_id: uuid.UUID | None
    sections: int = 0
    blocks: int = 0
    cards: int = 0
    flagged: int = 0
    skipped: bool = False


def clock(ms: int) -> str:
    seconds = ms // 1000
    hours, minutes = divmod(seconds // 60, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds % 60:02d}"
    return f"{minutes:02d}:{seconds % 60:02d}"


def numbered(lines: Iterable[Line]) -> str:
    return "\n".join(f"[S{line.seq:04d} {clock(line.start_ms)}] {line.text}" for line in lines)


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, LANGUAGE_NAMES.get(base_language(code), code))


# --- Prompts and answer schemas ------------------------------------------------------

LINES_HELP = (
    "Transcript lines look like `[S0012 03:41] text`: S0012 is line number 12, 03:41 the "
    "time in the recording."
)

OUTLINE_SYSTEM = (
    "You organise part of a university lecture transcript into sections. "
    + LINES_HELP
    + " Split the given lines into consecutive sections by topic, usually 5 to 30 lines "
    "each. Give each section a short, specific title in {language}; when the lecture's "
    "slide titles are given and one matches a section, prefer it. Answer with JSON: "
    "`sections`, each with `title`, `seq_from` and `seq_to` (line numbers)."
)
SLIDES_HELP = (
    " Slides shown in the lecture may follow the lines, marked `[Slide 4]`. Use them only "
    "to understand terms, spelling and structure: write what the lecturer says, and cite "
    "transcript line numbers only, never slides."
)
SECTION_SYSTEM = (
    "You write study notes for students from one section of a university lecture, in "
    "{language}. "
    + LINES_HELP
    + " Use only what the lecturer says in these lines: add no outside knowledge. Write "
    "short, precise blocks. Each block has a `kind` (definition, explanation, example, "
    "formula, key_point or relationship), its `text`, and `sources`: the line numbers it "
    "comes from (12 for S0012). Write formulas in LaTeX. Where the lecture is unclear, "
    "still write the block and set `uncertain` to true. Answer with JSON: `blocks`." + SLIDES_HELP
)
CARDS_SYSTEM = (
    "You write flashcards in {language} for students revising one section of a "
    "university lecture. "
    + LINES_HELP
    + " Write at most {limit} cards on the most important ideas, using only what the "
    "lecturer says. Each card has a short `question`, a precise `answer`, and `sources`: "
    "the line numbers it comes from. Answer with JSON: `cards`." + SLIDES_HELP
)
SUMMARY_SYSTEM = (
    "You summarise a university lecture in {language} from its study notes, grouped "
    "under `## section` headings. Notes look like `[b12] text (sources: 40, 41)`. Write "
    "3 to 8 points that cover the main ideas in lecture order, about one per section. "
    "Each point combines several notes in your own words: do not copy a note. Use only "
    "the notes. Put in `sources` the line numbers after 'sources:' of the notes it "
    "summarises; never write sources in the text. Answer with JSON: `points`."
)
# A model sometimes copies the `(sources: ...)` suffix of the notes into its text.
SOURCES_SUFFIX = re.compile(r"\s*\((?:sources?|lines?)\s*:[\d,\s]*\)\s*$", re.IGNORECASE)
VERIFY_SYSTEM = (
    "You check study material against a university lecture transcript. "
    + LINES_HELP
    + " Items look like `[b3] text (sources: 12, 13)`. For each item decide, from its "
    "cited lines only: `supported` (the lines say it), `partial` (some of it is not in "
    "the lines) or `unsupported` (the lines do not say it). When it is not supported, "
    "give a short `reason` in {language}. Answer with JSON: `verdicts`, each with the "
    "item `id`, `verdict` and `reason`."
)

INT_LIST = {"type": "array", "items": {"type": "integer"}}
OUTLINE_SCHEMA = {
    "type": "object",
    "properties": {
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "seq_from": {"type": "integer"},
                    "seq_to": {"type": "integer"},
                },
                "required": ["title", "seq_from", "seq_to"],
            },
        }
    },
    "required": ["sections"],
}
SECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "blocks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": sorted(KINDS)},
                    "text": {"type": "string"},
                    "sources": INT_LIST,
                    "uncertain": {"type": "boolean"},
                },
                "required": ["kind", "text", "sources", "uncertain"],
            },
        }
    },
    "required": ["blocks"],
}
CARDS_SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                    "sources": INT_LIST,
                },
                "required": ["question", "answer", "sources"],
            },
        }
    },
    "required": ["cards"],
}
SUMMARY_SCHEMA = {
    "type": "object",
    "properties": {
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"text": {"type": "string"}, "sources": INT_LIST},
                "required": ["text", "sources"],
            },
        }
    },
    "required": ["points"],
}
VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": sorted(VERDICTS)},
                    "reason": {"type": "string"},
                },
                "required": ["id", "verdict", "reason"],
            },
        }
    },
    "required": ["verdicts"],
}


# --- Answer validation ---------------------------------------------------------------


def _items(answer: Any, key: str) -> list[dict[str, Any]]:
    values = answer.get(key) if isinstance(answer, dict) else None
    return [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []


def _text(value: Any, limit: int = 4000) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _sources(value: Any, allowed: set[int]) -> list[int]:
    """Valid cited line numbers, deduplicated and sorted."""
    if not isinstance(value, list):
        return []
    found = {item for item in value if isinstance(item, int) and item in allowed}
    return sorted(found)


def sections_from(answer: Any, window: Sequence[Line]) -> list[tuple[str, list[Line]]]:
    """Consecutive sections covering every line of the window, whatever the model said."""
    seqs = [line.seq for line in window]
    starts: dict[int, str] = {}
    for item in _items(answer, "sections"):
        start = item.get("seq_from")
        title = _text(item.get("title"), 200)
        if isinstance(start, int) and title:
            # Snap to the first line at or after the model's start.
            snapped = next((seq for seq in seqs if seq >= start), None)
            if snapped is not None and snapped not in starts:
                starts[snapped] = title
    if not starts:
        starts = {seqs[0]: ""}
    elif seqs[0] not in starts:
        first = min(starts)
        starts[seqs[0]] = starts.pop(first)
    ordered = sorted(starts)
    result: list[tuple[str, list[Line]]] = []
    for index, start in enumerate(ordered):
        end = ordered[index + 1] if index + 1 < len(ordered) else None
        lines = [line for line in window if line.seq >= start and (end is None or line.seq < end)]
        # Long sections are split so each request stays small and detailed.
        result.extend(
            (starts[start], lines[part : part + MAX_SECTION_LINES])
            for part in range(0, len(lines), MAX_SECTION_LINES)
        )
    return result


def blocks_from(answer: Any, allowed: set[int], next_id: Callable[[str], str]) -> list[Block]:
    blocks = []
    for item in _items(answer, "blocks"):
        text = _text(item.get("text"))
        sources = _sources(item.get("sources"), allowed)
        if not text or not sources:
            continue  # every AI block must cite the transcript
        kind = item.get("kind")
        blocks.append(
            Block(
                id=next_id("b"),
                kind=kind if kind in KINDS else "key_point",
                text=text,
                sources=sources,
                uncertain=item.get("uncertain") is True,
            )
        )
    return blocks


def cards_from(answer: Any, allowed: set[int]) -> list[dict[str, Any]]:
    cards = []
    for item in _items(answer, "cards")[:MAX_CARDS_PER_SECTION]:
        question, answer_text = _text(item.get("question")), _text(item.get("answer"))
        sources = _sources(item.get("sources"), allowed)
        if question and answer_text and sources:
            cards.append({"question": question, "answer": answer_text, "sources": sources})
    return cards


def apply_verdicts(answer: Any, items: dict[str, Checked | dict[str, Any]]) -> None:
    """Store each verdict on its item; items the check skipped count as partial."""
    given: dict[str, tuple[str, str]] = {}
    for item in _items(answer, "verdicts"):
        key, verdict = item.get("id"), item.get("verdict")
        if isinstance(key, str) and verdict in VERDICTS:
            given[key] = (str(verdict), _text(item.get("reason"), 500))
    for key, target in items.items():
        verdict, reason = given.get(key, ("partial", NO_ANSWER))
        reason_or_none = reason if verdict != "supported" and reason else None
        if isinstance(target, Checked):
            target.verdict = verdict  # type: ignore[assignment]
            target.reason = reason_or_none
        else:
            target["verdict"] = verdict
            target["reason"] = reason_or_none


# --- Generation ----------------------------------------------------------------------


class Generator:
    def __init__(self, llm: LLMClient, language: str, slides: Sequence[str] | None = None) -> None:
        self.llm = llm
        self.language = language_name(language)
        # The text of each slide page, if the teacher uploaded slides (ADR 0030).
        self.slides = list(slides or [])
        self.usage = Usage()
        self.counter = 0

    def next_id(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}{self.counter}"

    async def ask(self, task: Task, system: str, user: str, schema: dict[str, Any]) -> Any:
        for attempt in range(TRIES):
            try:
                answer, usage = await self.llm.complete_json(
                    task, system=system, user=user, schema=schema
                )
            except LLMError as exc:
                logger.warning(
                    "materials.llm_retry",
                    extra={"task": task, "attempt": attempt + 1, "error": str(exc)},
                )
                continue
            self.usage.add(usage)
            return answer
        raise LLMError(f"{task}-failed")

    async def outline(self, lines: Sequence[Line]) -> list[tuple[str, list[Line]]]:
        sections: list[tuple[str, list[Line]]] = []
        for start in range(0, len(lines), OUTLINE_WINDOW):
            window = lines[start : start + OUTLINE_WINDOW]
            answer = await self.ask(
                "outline",
                OUTLINE_SYSTEM.format(language=self.language),
                numbered(window) + self.slide_titles(),
                OUTLINE_SCHEMA,
            )
            sections += sections_from(answer, window)
        return sections

    async def section(self, title: str, lines: list[Line]) -> Draft:
        allowed = {line.seq for line in lines}
        user = f"Section: {title}\n\n{numbered(lines)}" if title else numbered(lines)
        pages = relevant_pages(self.slides, " ".join(line.text for line in lines))
        if pages:
            user += "\n\nSlides:\n" + slide_context(self.slides, pages)
        blocks = blocks_from(
            await self.ask(
                "section", SECTION_SYSTEM.format(language=self.language), user, SECTION_SCHEMA
            ),
            allowed,
            self.next_id,
        )
        cards = cards_from(
            await self.ask(
                "flashcards",
                CARDS_SYSTEM.format(language=self.language, limit=MAX_CARDS_PER_SECTION),
                user,
                CARDS_SCHEMA,
            ),
            allowed,
        )
        return Draft(title=title, lines=lines, blocks=blocks, cards=cards)

    def slide_titles(self) -> str:
        titles = [
            f"[Slide {number}] {' '.join(page.split()[:10])}"
            for number, page in enumerate(self.slides, start=1)
            if page
        ]
        if not titles:
            return ""
        return "\n\nSlide titles:\n" + "\n".join(titles)[:1500]

    async def verify(
        self, items: dict[str, Checked | dict[str, Any]], lines: dict[int, Line]
    ) -> None:
        if not items:
            return
        cited: set[int] = set()
        described = []
        for key, item in items.items():
            if isinstance(item, Checked):
                text, sources = item.text, item.sources
            else:
                text = f"Q: {item['question']} A: {item['answer']}"
                sources = item["sources"]
            cited.update(sources)
            described.append(f"[{key}] {text} (sources: {', '.join(map(str, sources))})")
        user = (
            "Transcript lines:\n"
            + numbered(lines[seq] for seq in sorted(cited) if seq in lines)
            + "\n\nItems:\n"
            + "\n".join(described)
        )
        try:
            answer = await self.ask(
                "verify", VERIFY_SYSTEM.format(language=self.language), user, VERIFY_SCHEMA
            )
        except LLMError:
            answer = {}  # unchecked items are flagged as partial
        apply_verdicts(answer, items)

    async def summary(self, notes: NotesContent, allowed: set[int]) -> SummaryContent:
        described = []
        for section in notes.sections:
            if not section.blocks:
                continue
            described.append(f"## {section.title}")
            described.extend(
                f"[{block.id}] {block.text} (sources: {', '.join(map(str, block.sources))})"
                for block in section.blocks
            )
        if not described:
            return SummaryContent()
        answer = await self.ask(
            "summary",
            SUMMARY_SYSTEM.format(language=self.language),
            "\n".join(described),
            SUMMARY_SCHEMA,
        )
        points = []
        for item in _items(answer, "points")[:10]:
            text = SOURCES_SUFFIX.sub("", _text(item.get("text")))
            sources = _sources(item.get("sources"), allowed)
            if text and sources:
                points.append(Checked(id=self.next_id("p"), text=text, sources=sources))
        return SummaryContent(points=points)

    async def run(self, lines: list[Line]) -> tuple[NotesContent, SummaryContent, list[Draft]]:
        by_seq = {line.seq: line for line in lines}
        drafts = [await self.section(title, part) for title, part in await self.outline(lines)]
        for index, draft in enumerate(drafts):
            items: dict[str, Checked | dict[str, Any]] = {block.id: block for block in draft.blocks}
            for number, card in enumerate(draft.cards):
                items[f"c{index}_{number}"] = card
            await self.verify(items, by_seq)
        notes = NotesContent(
            sections=[
                Section(
                    id=self.next_id("s"),
                    title=draft.title or f"{clock(draft.lines[0].start_ms)}",
                    blocks=draft.blocks,
                )
                for draft in drafts
                if draft.blocks
            ]
        )
        summary = await self.summary(notes, set(by_seq))
        await self.verify({point.id: point for point in summary.points}, by_seq)
        return notes, summary, drafts


# --- Job -----------------------------------------------------------------------------


async def teacher_touched(db: AsyncSession, lecture_id: uuid.UUID) -> bool:
    """Has a teacher edited, reviewed or published this lecture's materials?"""
    deck = select(Material.id).where(Material.lecture_id == lecture_id)
    edited = await db.scalar(
        select(
            exists().where(
                MaterialVersion.material_id.in_(deck), MaterialVersion.author_type == "teacher"
            )
        )
    )
    reviewed = await db.scalar(
        select(
            exists().where(
                Flashcard.deck_id.in_(deck),
                (Flashcard.status.in_(["approved", "rejected"])) | (~Flashcard.ai_generated),
            )
        )
    )
    lecture = await db.get(Lecture, lecture_id)
    return bool(edited or reviewed or (lecture and lecture.materials_published_at))


async def material_for(
    db: AsyncSession, lecture_id: uuid.UUID, kind: MaterialKind, language: str
) -> Material:
    material = await db.scalar(
        select(Material).where(
            Material.lecture_id == lecture_id,
            Material.kind == kind.value,
            Material.language == language,
        )
    )
    if material is None:
        material = Material(lecture_id=lecture_id, kind=kind.value, language=language)
        db.add(material)
        await db.flush()
    return material


async def next_version(db: AsyncSession, material_id: uuid.UUID) -> int:
    latest = await db.scalar(
        select(func.max(MaterialVersion.version)).where(MaterialVersion.material_id == material_id)
    )
    return (latest or 0) + 1


async def generate_materials(
    sessionmaker: async_sessionmaker[AsyncSession],
    llm: LLMClient,
    lecture_id: uuid.UUID,
    *,
    force: bool,
) -> GenerateResult:
    """Generate drafts from the current transcript. Without `force` (the automatic run
    after a final transcript), nothing a teacher has touched is replaced."""
    async with sessionmaker() as db:
        lecture = await db.get(Lecture, lecture_id)
        if lecture is None:
            return GenerateResult(None, skipped=True)
        recording_open = await db.scalar(
            select(
                exists().where(
                    RecordingSession.lecture_id == lecture_id,
                    RecordingSession.status.in_(OPEN_STATUSES),
                )
            )
        )
        if recording_open:
            raise JobDeferred()
        if not force and await teacher_touched(db, lecture_id):
            return GenerateResult(None, skipped=True)
        transcript = await current_transcript(db, lecture_id)
        rows = (
            list(
                await db.scalars(
                    select(TranscriptSegment)
                    .where(TranscriptSegment.transcript_id == transcript.id)
                    .order_by(TranscriptSegment.seq)
                )
            )
            if transcript is not None
            else []
        )
        lines = [Line(row.seq, row.start_ms, row.text) for row in rows if row.text.strip()]
        if transcript is None or not lines:
            return GenerateResult(None, skipped=True)
        language = lecture.source_language
        slides = await slides_for(db, lecture_id)
        slide_pages = list(slides.pages) if slides is not None else []
        run = GenerationRun(
            lecture_id=lecture_id,
            transcript_id=transcript.id,
            model=llm.model,
            prompt_version=PROMPT_VERSION,
        )
        db.add(run)
        await db.commit()
        run_id, transcript_id = run.id, transcript.id

    started = time.monotonic()
    generator = Generator(llm, language, slide_pages)
    try:
        notes, summary, drafts = await generator.run(lines)
    except Exception as exc:
        async with sessionmaker() as db:
            await db.execute(
                update(GenerationRun)
                .where(GenerationRun.id == run_id)
                .values(
                    status="failed",
                    error=type(exc).__name__ if not isinstance(exc, LLMError) else str(exc),
                    input_tokens=generator.usage.input_tokens,
                    output_tokens=generator.usage.output_tokens,
                    duration_ms=int((time.monotonic() - started) * 1000),
                    finished_at=now_utc(),
                )
            )
            await db.commit()
        raise

    async with sessionmaker() as db:
        await lock_lecture(db, lecture_id)
        for kind, content in (
            (MaterialKind.NOTES, notes.model_dump(mode="json")),
            (MaterialKind.SUMMARY, summary.model_dump(mode="json")),
        ):
            material = await material_for(db, lecture_id, kind, language)
            db.add(
                MaterialVersion(
                    material_id=material.id,
                    version=await next_version(db, material.id),
                    content=content,
                    author_type="ai",
                    generation_run_id=run_id,
                    transcript_id=transcript_id,
                )
            )
        deck = await material_for(db, lecture_id, MaterialKind.FLASHCARDS, language)
        await db.execute(
            update(Flashcard)
            .where(Flashcard.deck_id == deck.id, Flashcard.status != CardStatus.RETIRED.value)
            .values(status=CardStatus.RETIRED.value)
        )
        last = await db.scalar(
            select(func.max(Flashcard.position)).where(Flashcard.deck_id == deck.id)
        )
        position = (last or 0) + 1
        cards = [card for draft in drafts for card in draft.cards]
        for card in cards:
            db.add(
                Flashcard(
                    deck_id=deck.id,
                    position=position,
                    question=card["question"],
                    answer=card["answer"],
                    sources=card["sources"],
                    verdict=card.get("verdict"),
                    verdict_reason=card.get("reason"),
                    generation_run_id=run_id,
                )
            )
            position += 1
        await db.execute(
            update(GenerationRun)
            .where(GenerationRun.id == run_id)
            .values(
                status="succeeded",
                input_tokens=generator.usage.input_tokens,
                output_tokens=generator.usage.output_tokens,
                duration_ms=int((time.monotonic() - started) * 1000),
                finished_at=now_utc(),
            )
        )
        await db.commit()
    blocks = [block for section in notes.sections for block in section.blocks]
    flagged = sum(item.flagged for item in [*blocks, *summary.points]) + sum(
        card.get("verdict") in ("partial", "unsupported") for card in cards
    )
    return GenerateResult(
        run_id,
        sections=len(notes.sections),
        blocks=len(blocks),
        cards=len(cards),
        flagged=flagged,
    )
