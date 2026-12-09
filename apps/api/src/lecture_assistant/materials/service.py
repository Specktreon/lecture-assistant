"""Reading and editing study materials (ADR 0026)."""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.materials.models import (
    CardStatus,
    Flashcard,
    Material,
    MaterialKind,
    MaterialVersion,
)
from lecture_assistant.materials.schemas import (
    Block,
    CardOut,
    Checked,
    DeckCard,
    DeckContent,
    NotesContent,
    NotesEdit,
    Section,
    SummaryContent,
    SummaryEdit,
)


def new_id(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


async def materials_of(db: AsyncSession, lecture_id: uuid.UUID) -> dict[str, Material]:
    rows = await db.scalars(select(Material).where(Material.lecture_id == lecture_id))
    return {row.kind: row for row in rows}


async def latest_version(db: AsyncSession, material: Material | None) -> MaterialVersion | None:
    if material is None:
        return None
    return await db.scalar(
        select(MaterialVersion)
        .where(MaterialVersion.material_id == material.id)
        .order_by(MaterialVersion.version.desc())
        .limit(1)
    )


async def published_version(db: AsyncSession, material: Material | None) -> MaterialVersion | None:
    if material is None or material.published_version is None:
        return None
    return await db.scalar(
        select(MaterialVersion).where(
            MaterialVersion.material_id == material.id,
            MaterialVersion.version == material.published_version,
        )
    )


async def draft_cards(db: AsyncSession, deck: Material | None) -> list[Flashcard]:
    if deck is None:
        return []
    return list(
        await db.scalars(
            select(Flashcard)
            .where(Flashcard.deck_id == deck.id, Flashcard.status != CardStatus.RETIRED.value)
            .order_by(Flashcard.position)
        )
    )


def card_out(card: Flashcard) -> CardOut:
    return CardOut(
        id=card.id,
        question=card.question,
        answer=card.answer,
        sources=list(card.sources),
        status=card.status,  # type: ignore[arg-type]
        verdict=card.verdict,  # type: ignore[arg-type]
        reason=card.verdict_reason,
        ai_generated=card.ai_generated,
    )


def card_flagged(card: Flashcard) -> bool:
    """A card the fact check doubted, still waiting for the teacher."""
    return card.status == CardStatus.PENDING.value and card.verdict in ("partial", "unsupported")


def publishable_cards(cards: list[Flashcard]) -> list[Flashcard]:
    """Approved cards, plus pending ones nothing was found wrong with."""
    return [
        card
        for card in cards
        if card.status == CardStatus.APPROVED.value
        or (card.status == CardStatus.PENDING.value and not card_flagged(card))
    ]


def deck_content(cards: list[Flashcard]) -> DeckContent:
    return DeckContent(
        cards=[
            DeckCard(id=c.id, question=c.question, answer=c.answer, sources=list(c.sources))
            for c in cards
        ]
    )


def flagged_items(notes: NotesContent | None, summary: SummaryContent | None) -> int:
    blocks: list[Checked] = [
        block for section in (notes.sections if notes else []) for block in section.blocks
    ]
    return sum(item.flagged for item in [*blocks, *(summary.points if summary else [])])


def merge_notes(previous: NotesContent, edit: NotesEdit) -> NotesContent:
    """Apply a teacher's edit. Citations and verdicts stay the server's: blocks keep
    theirs by id; added blocks have none. Changing a flagged block's text resolves it."""
    known = {block.id: block for section in previous.sections for block in section.blocks}
    titles = {section.id for section in previous.sections}
    sections = []
    for section in edit.sections:
        blocks = []
        for block in section.blocks:
            old = known.pop(block.id, None) if block.id else None
            if old is None:
                blocks.append(Block(id=new_id("t"), kind=block.kind, text=block.text))
                continue
            blocks.append(
                Block(
                    id=old.id,
                    kind=block.kind,
                    text=block.text,
                    sources=old.sources,
                    verdict=old.verdict,
                    reason=old.reason,
                    uncertain=old.uncertain,
                    resolved=old.resolved or block.resolved or block.text != old.text,
                )
            )
        section_id = section.id if section.id in titles else new_id("s")
        titles.discard(section_id)
        sections.append(Section(id=section_id, title=section.title, blocks=blocks))
    return NotesContent(sections=sections)


def merge_summary(previous: SummaryContent, edit: SummaryEdit) -> SummaryContent:
    known = {point.id: point for point in previous.points}
    points = []
    for point in edit.points:
        old = known.pop(point.id, None) if point.id else None
        if old is None:
            points.append(Checked(id=new_id("t"), text=point.text))
            continue
        points.append(
            Checked(
                id=old.id,
                text=point.text,
                sources=old.sources,
                verdict=old.verdict,
                reason=old.reason,
                uncertain=old.uncertain,
                resolved=old.resolved or point.resolved or point.text != old.text,
            )
        )
    return SummaryContent(points=points)


def parse(kind: MaterialKind, version: MaterialVersion | None) -> Any:
    if version is None:
        return None
    if kind is MaterialKind.NOTES:
        return NotesContent.model_validate(version.content)
    if kind is MaterialKind.SUMMARY:
        return SummaryContent.model_validate(version.content)
    return DeckContent.model_validate(version.content)
