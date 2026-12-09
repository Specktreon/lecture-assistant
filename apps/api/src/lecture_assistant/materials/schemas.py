"""Study material content and API shapes (ADR 0026).

Notes are sections of typed blocks; the summary is a list of points. Every AI item
cites transcript lines (`sources`, line numbers) and carries the fact check's verdict.
Sources and verdicts are owned by the server: a teacher edits text and marks flagged
items as resolved.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

BlockKind = Literal["definition", "explanation", "example", "formula", "key_point", "relationship"]
Verdict = Literal["supported", "partial", "unsupported"]
Rating = Literal["again", "hard", "good", "easy"]
ItemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ItemId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,40}$")]


class Out(BaseModel):
    """Response shapes: fields with defaults are still always present."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Checked(Out):
    """Fields shared by note blocks and summary points."""

    id: str
    text: str
    sources: list[int] = Field(default_factory=list)
    # None: written by a teacher, nothing to check.
    verdict: Verdict | None = None
    reason: str | None = None
    uncertain: bool = False
    resolved: bool = False

    @property
    def flagged(self) -> bool:
        """Needs the teacher's attention before publishing."""
        return not self.resolved and (self.uncertain or self.verdict in ("partial", "unsupported"))


class Block(Checked):
    kind: BlockKind = "key_point"


class Section(Out):
    id: str
    title: str
    blocks: list[Block] = Field(default_factory=list)


class NotesContent(Out):
    sections: list[Section] = Field(default_factory=list)


class SummaryContent(Out):
    points: list[Checked] = Field(default_factory=list)


class CardOut(Out):
    id: uuid.UUID
    question: str
    answer: str
    sources: list[int]
    status: Literal["pending", "approved", "rejected"]
    verdict: Verdict | None = None
    reason: str | None = None
    ai_generated: bool = True


class DeckCard(Out):
    """A card as published to students."""

    id: uuid.UUID
    question: str
    answer: str
    sources: list[int]


class DeckContent(Out):
    cards: list[DeckCard] = Field(default_factory=list)


# --- Teacher edits -----------------------------------------------------------------


class BlockEdit(BaseModel):
    # Omitted for a block the teacher adds; existing ids keep their citations.
    id: ItemId | None = None
    kind: BlockKind = "key_point"
    text: ItemText
    resolved: bool = False


class SectionEdit(BaseModel):
    id: ItemId | None = None
    title: Title
    blocks: list[BlockEdit] = Field(max_length=200)


class NotesEdit(BaseModel):
    # The version the teacher was editing: a save never overwrites a newer one.
    base_version: int
    sections: list[SectionEdit] = Field(max_length=100)


class PointEdit(BaseModel):
    id: ItemId | None = None
    text: ItemText
    resolved: bool = False


class SummaryEdit(BaseModel):
    base_version: int
    points: list[PointEdit] = Field(max_length=100)


class CardEdit(BaseModel):
    question: ItemText | None = None
    answer: ItemText | None = None
    status: Literal["pending", "approved", "rejected"] | None = None


class CardCreate(BaseModel):
    question: ItemText
    answer: ItemText


# --- Views ---------------------------------------------------------------------------


class GenerationStatus(BaseModel):
    status: Literal["pending", "running", "succeeded", "failed"]
    attempts: int
    error: str | None
    updated_at: datetime


class NotesOut(BaseModel):
    version: int
    author_type: Literal["ai", "teacher"]
    created_at: datetime
    content: NotesContent


class SummaryOut(BaseModel):
    version: int
    author_type: Literal["ai", "teacher"]
    created_at: datetime
    content: SummaryContent


class MaterialsView(Out):
    """A lecture's notes, summary and flashcards.

    Staff see the latest drafts with the fact check's flags; students see the version
    published by the teacher, and only approved cards."""

    language: str
    published_at: datetime | None
    can_edit: bool
    notes: NotesOut | None = None
    summary: SummaryOut | None = None
    cards: list[CardOut] = Field(default_factory=list)
    # Staff only: items still needing attention, and the generation job.
    flagged: int = 0
    pending_cards: int = 0
    generation: GenerationStatus | None = None
    model: str | None = None


class MaterialsPublication(BaseModel):
    published_at: datetime | None


# --- Study ---------------------------------------------------------------------------


class StudyCard(Out):
    id: uuid.UUID
    question: str
    answer: str
    sources: list[int]
    # None: never studied. Otherwise when the card is due again.
    due_at: datetime | None = None
    reps: int = 0


class StudyDeck(Out):
    cards: list[StudyCard]
    due: int


class ReviewRequest(BaseModel):
    rating: Rating


class ReviewOut(BaseModel):
    card_id: uuid.UUID
    rating: Rating
    due_at: datetime
    interval_days: float
