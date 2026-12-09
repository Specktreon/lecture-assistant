"""Study materials: teacher review and publication, student reading and study
(Milestone I, ADRs 0026 and 0027).

Staff see the latest drafts with the fact check's flags; students see the versions the
teacher published, and only once published (404 before). Edits, card decisions and
publication are audited.
"""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from sqlalchemy import func, select

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import ConflictError, NotFoundError
from lecture_assistant.jobs.models import JobKind
from lecture_assistant.jobs.service import enqueue, latest_job
from lecture_assistant.lectures.service import LectureScope, lecture_scope
from lecture_assistant.live.models import OPEN_STATUSES, RecordingSession
from lecture_assistant.materials.generate import material_for, next_version
from lecture_assistant.materials.models import (
    CardStatus,
    Flashcard,
    FlashcardReview,
    GenerationRun,
    MaterialKind,
    MaterialVersion,
)
from lecture_assistant.materials.schedule import CardState, schedule
from lecture_assistant.materials.schemas import (
    CardCreate,
    CardEdit,
    CardOut,
    DeckContent,
    GenerationStatus,
    MaterialsPublication,
    MaterialsView,
    NotesContent,
    NotesEdit,
    NotesOut,
    ReviewOut,
    ReviewRequest,
    StudyCard,
    StudyDeck,
    SummaryContent,
    SummaryEdit,
    SummaryOut,
)
from lecture_assistant.materials.service import (
    card_flagged,
    card_out,
    deck_content,
    draft_cards,
    flagged_items,
    latest_version,
    materials_of,
    merge_notes,
    merge_summary,
    parse,
    publishable_cards,
    published_version,
)
from lecture_assistant.policy import Action
from lecture_assistant.transcripts.models import Transcript
from lecture_assistant.transcripts.service import lock_lecture

router = APIRouter(prefix="/api/v1", tags=["materials"])


class MaterialsNotPublishedError(NotFoundError):
    code = "materials-not-published"
    title = "These study materials are not published yet"


class MaterialsChangedError(ConflictError):
    code = "materials-changed"
    title = "The materials changed; reload them before editing"


class MaterialsEmptyError(ConflictError):
    code = "materials-empty"
    title = "There are no notes to publish yet"


class MaterialsFlaggedError(ConflictError):
    code = "materials-flagged"
    title = "Some items flagged by the fact check still need a decision"


class NothingToGenerateError(ConflictError):
    code = "nothing-to-generate"
    title = "There is no finished transcript to generate materials from"


def _notes(version: MaterialVersion | None) -> NotesOut | None:
    if version is None:
        return None
    return NotesOut(
        version=version.version,
        author_type=version.author_type,  # type: ignore[arg-type]
        created_at=version.created_at,
        content=NotesContent.model_validate(version.content),
    )


def _summary(version: MaterialVersion | None) -> SummaryOut | None:
    if version is None:
        return None
    return SummaryOut(
        version=version.version,
        author_type=version.author_type,  # type: ignore[arg-type]
        created_at=version.created_at,
        content=SummaryContent.model_validate(version.content),
    )


async def _generation(db: DbSession, lecture_id: uuid.UUID) -> GenerationStatus | None:
    job = await latest_job(db, lecture_id, JobKind.GENERATE_MATERIALS)
    if job is None:
        return None
    return GenerationStatus(
        status=job.status,  # type: ignore[arg-type]
        attempts=job.attempts,
        error=job.last_error,
        updated_at=job.updated_at,
    )


@router.get("/lectures/{lecture_id}/materials", operation_id="getMaterials")
async def get_materials(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_READ))],
) -> MaterialsView:
    """Notes, summary and flashcards of a lecture."""
    lecture = scope.lecture
    staff = scope.manage
    if not staff and lecture.materials_published_at is None:
        raise MaterialsNotPublishedError()
    materials = await materials_of(db, lecture.id)
    view = MaterialsView(
        language=lecture.source_language,
        published_at=lecture.materials_published_at,
        can_edit=staff,
    )
    if not staff:
        view.notes = _notes(await published_version(db, materials.get("notes")))
        view.summary = _summary(await published_version(db, materials.get("summary")))
        deck = parse(
            MaterialKind.FLASHCARDS, await published_version(db, materials.get("flashcards"))
        )
        view.cards = [
            CardOut(**card.model_dump(), status="approved")
            for card in (deck or DeckContent()).cards
        ]
        return view
    notes = await latest_version(db, materials.get("notes"))
    summary = await latest_version(db, materials.get("summary"))
    cards = await draft_cards(db, materials.get("flashcards"))
    view.notes, view.summary = _notes(notes), _summary(summary)
    view.cards = [card_out(card) for card in cards]
    view.flagged = flagged_items(
        view.notes.content if view.notes else None, view.summary.content if view.summary else None
    ) + sum(card_flagged(card) for card in cards)
    view.pending_cards = sum(card.status == CardStatus.PENDING.value for card in cards)
    view.generation = await _generation(db, lecture.id)
    run_id = notes.generation_run_id if notes else None
    if run_id is not None:
        view.model = await db.scalar(select(GenerationRun.model).where(GenerationRun.id == run_id))
    return view


async def _save(
    db: DbSession,
    scope: LectureScope,
    kind: MaterialKind,
    base_version: int,
    merge: Callable[[Any], NotesContent | SummaryContent],
) -> MaterialVersion:
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    material = (await materials_of(db, lecture.id)).get(kind.value)
    current = await latest_version(db, material)
    if material is None or current is None or current.version != base_version:
        raise MaterialsChangedError()
    content = merge(parse(kind, current))
    version = MaterialVersion(
        material_id=material.id,
        version=await next_version(db, material.id),
        content=content.model_dump(mode="json"),
        author_type="teacher",
        author_id=scope.course.principal.id,
        transcript_id=current.transcript_id,
    )
    db.add(version)
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action=f"materials.{kind.value}_edited",
        target_type="lecture",
        target_id=lecture.id,
        before={"version": current.version},
        after={"version": version.version},
    )
    await db.commit()
    await db.refresh(version)
    return version


@router.put("/lectures/{lecture_id}/materials/notes", operation_id="saveNotes")
async def save_notes(
    body: NotesEdit,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_EDIT))],
) -> NotesOut:
    """Save the teacher's notes as a new version, based on `base_version`."""
    version = await _save(
        db, scope, MaterialKind.NOTES, body.base_version, lambda old: merge_notes(old, body)
    )
    out = _notes(version)
    assert out is not None  # noqa: S101 - just saved
    return out


@router.put("/lectures/{lecture_id}/materials/summary", operation_id="saveSummary")
async def save_summary(
    body: SummaryEdit,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_EDIT))],
) -> SummaryOut:
    version = await _save(
        db, scope, MaterialKind.SUMMARY, body.base_version, lambda old: merge_summary(old, body)
    )
    out = _summary(version)
    assert out is not None  # noqa: S101 - just saved
    return out


@router.post(
    "/lectures/{lecture_id}/flashcards",
    status_code=status.HTTP_201_CREATED,
    operation_id="createFlashcard",
)
async def create_flashcard(
    body: CardCreate,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_EDIT))],
) -> CardOut:
    """A card written by the teacher; approved at once."""
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    deck = await material_for(db, lecture.id, MaterialKind.FLASHCARDS, lecture.source_language)
    cards = await draft_cards(db, deck)
    card = Flashcard(
        deck_id=deck.id,
        position=max((c.position for c in cards), default=0) + 1,
        question=body.question,
        answer=body.answer,
        sources=[],
        status=CardStatus.APPROVED.value,
        ai_generated=False,
    )
    db.add(card)
    await db.flush()
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="flashcard.created",
        target_type="lecture",
        target_id=lecture.id,
        after={"card_id": str(card.id)},
    )
    await db.commit()
    await db.refresh(card)
    return card_out(card)


async def _card(db: DbSession, lecture_id: uuid.UUID, card_id: uuid.UUID) -> Flashcard:
    deck = (await materials_of(db, lecture_id)).get(MaterialKind.FLASHCARDS.value)
    card = await db.get(Flashcard, card_id) if deck is not None else None
    if card is None or deck is None or card.deck_id != deck.id:
        raise NotFoundError()
    return card


@router.patch("/lectures/{lecture_id}/flashcards/{card_id}", operation_id="updateFlashcard")
async def update_flashcard(
    card_id: uuid.UUID,
    body: CardEdit,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_EDIT))],
) -> CardOut:
    """Edit a card's text, or approve or reject it."""
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    card = await _card(db, lecture.id, card_id)
    if card.status == CardStatus.RETIRED.value:
        raise NotFoundError()
    before = {"status": card.status, "question": card.question, "answer": card.answer}
    if body.question is not None:
        card.question = body.question
    if body.answer is not None:
        card.answer = body.answer
    if body.status is not None:
        card.status = body.status
    after = {"status": card.status, "question": card.question, "answer": card.answer}
    if after != before:
        record_audit(
            db,
            actor_id=scope.course.principal.id,
            action="flashcard.updated",
            target_type="lecture",
            target_id=lecture.id,
            before={"card_id": str(card.id), **before},
            after={"card_id": str(card.id), **after},
        )
    await db.commit()
    await db.refresh(card)
    return card_out(card)


async def _set_published(
    db: DbSession, scope: LectureScope, *, publish: bool
) -> MaterialsPublication:
    scope.course.require_writable()
    lecture = scope.lecture
    await lock_lecture(db, lecture.id)
    materials = await materials_of(db, lecture.id)
    actor = scope.course.principal.id
    if not publish:
        if lecture.materials_published_at is None:
            return MaterialsPublication(published_at=None)
        for material in materials.values():
            material.published_version = None
        lecture.materials_published_at = None
        lecture.materials_published_by = None
        record_audit(
            db,
            actor_id=actor,
            action="materials.unpublished",
            target_type="lecture",
            target_id=lecture.id,
            before={"published": True},
            after={"published": False},
        )
        await db.commit()
        return MaterialsPublication(published_at=None)

    notes = await latest_version(db, materials.get("notes"))
    summary = await latest_version(db, materials.get("summary"))
    notes_content = parse(MaterialKind.NOTES, notes)
    if notes is None or not any(section.blocks for section in notes_content.sections):
        raise MaterialsEmptyError()
    cards = await draft_cards(db, materials.get("flashcards"))
    if flagged_items(notes_content, parse(MaterialKind.SUMMARY, summary)) or any(
        card_flagged(card) for card in cards
    ):
        raise MaterialsFlaggedError()
    published = publishable_cards(cards)
    for card in published:
        card.status = CardStatus.APPROVED.value  # publishing accepts the unflagged cards
    deck = await material_for(db, lecture.id, MaterialKind.FLASHCARDS, lecture.source_language)
    snapshot = MaterialVersion(
        material_id=deck.id,
        version=await next_version(db, deck.id),
        content=deck_content(published).model_dump(mode="json"),
        author_type="teacher",
        author_id=actor,
        transcript_id=notes.transcript_id,
    )
    db.add(snapshot)
    materials["notes"].published_version = notes.version
    if summary is not None:
        materials["summary"].published_version = summary.version
    deck.published_version = snapshot.version
    before = lecture.materials_published_at
    lecture.materials_published_at = now_utc()
    lecture.materials_published_by = actor
    record_audit(
        db,
        actor_id=actor,
        action="materials.published",
        target_type="lecture",
        target_id=lecture.id,
        before={"published": before is not None},
        after={
            "published": True,
            "notes_version": notes.version,
            "summary_version": summary.version if summary else None,
            "cards": len(published),
        },
    )
    await db.commit()
    return MaterialsPublication(published_at=lecture.materials_published_at)


@router.post("/lectures/{lecture_id}/materials/publish", operation_id="publishMaterials")
async def publish_materials(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_PUBLISH))],
) -> MaterialsPublication:
    """Publish the latest notes, summary and cards to the course's students. Refused
    while any item flagged by the fact check is unresolved; publishing again replaces
    what students see."""
    return await _set_published(db, scope, publish=True)


@router.post("/lectures/{lecture_id}/materials/unpublish", operation_id="unpublishMaterials")
async def unpublish_materials(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_PUBLISH))],
) -> MaterialsPublication:
    return await _set_published(db, scope, publish=False)


@router.post(
    "/lectures/{lecture_id}/materials/regenerate",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="regenerateMaterials",
)
async def regenerate_materials(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.MATERIALS_EDIT))],
) -> GenerationStatus:
    """Generate new drafts from the current transcript. Earlier versions are kept;
    unpublished cards are replaced. What students see changes only on publish."""
    scope.course.require_writable()
    lecture = scope.lecture
    has_transcript = await db.scalar(
        select(Transcript.id).where(Transcript.lecture_id == lecture.id, Transcript.is_current)
    )
    recording_open = await db.scalar(
        select(RecordingSession.id)
        .where(
            RecordingSession.lecture_id == lecture.id,
            RecordingSession.status.in_(OPEN_STATUSES),
        )
        .limit(1)
    )
    if not has_transcript or recording_open:
        raise NothingToGenerateError()
    await enqueue(db, lecture.id, JobKind.GENERATE_MATERIALS, payload={"force": True})
    record_audit(
        db,
        actor_id=scope.course.principal.id,
        action="materials.regenerate_requested",
        target_type="lecture",
        target_id=lecture.id,
    )
    await db.commit()
    generation = await _generation(db, lecture.id)
    assert generation is not None  # noqa: S101 - just enqueued or already pending
    return generation


# --- Study ---------------------------------------------------------------------------


async def _published_deck(db: DbSession, scope: LectureScope) -> DeckContent:
    lecture = scope.lecture
    if lecture.materials_published_at is None:
        raise MaterialsNotPublishedError()
    deck = (await materials_of(db, lecture.id)).get(MaterialKind.FLASHCARDS.value)
    content = parse(MaterialKind.FLASHCARDS, await published_version(db, deck))
    return content or DeckContent()


async def _last_reviews(
    db: DbSession, user_id: uuid.UUID, card_ids: list[uuid.UUID]
) -> dict[uuid.UUID, FlashcardReview]:
    if not card_ids:
        return {}
    # Ids grow with time: the highest id per card is its latest review.
    latest = (
        select(func.max(FlashcardReview.id))
        .where(FlashcardReview.user_id == user_id, FlashcardReview.flashcard_id.in_(card_ids))
        .group_by(FlashcardReview.flashcard_id)
    )
    rows = await db.scalars(select(FlashcardReview).where(FlashcardReview.id.in_(latest)))
    return {row.flashcard_id: row for row in rows}


@router.get("/lectures/{lecture_id}/flashcards/study", operation_id="getStudyDeck")
async def study_deck(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.FLASHCARDS_STUDY))],
) -> StudyDeck:
    """The published cards with this user's schedule: due and new cards first."""
    deck = await _published_deck(db, scope)
    last = await _last_reviews(db, scope.course.principal.id, [card.id for card in deck.cards])
    now = now_utc()
    cards = [
        StudyCard(
            id=card.id,
            question=card.question,
            answer=card.answer,
            sources=card.sources,
            due_at=last[card.id].due_at if card.id in last else None,
            reps=last[card.id].reps if card.id in last else 0,
        )
        for card in deck.cards
    ]
    never = datetime.min.replace(tzinfo=UTC)
    cards.sort(key=lambda card: card.due_at or never)
    due = sum(card.due_at is None or card.due_at <= now for card in cards)
    return StudyDeck(cards=cards, due=due)


@router.post(
    "/lectures/{lecture_id}/flashcards/{card_id}/reviews",
    status_code=status.HTTP_201_CREATED,
    operation_id="reviewFlashcard",
)
async def review_flashcard(
    card_id: uuid.UUID,
    body: ReviewRequest,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.FLASHCARDS_STUDY))],
) -> ReviewOut:
    """Rate a published card; returns when it is due again (ADR 0027)."""
    deck = await _published_deck(db, scope)
    if card_id not in {card.id for card in deck.cards}:
        raise NotFoundError()
    user_id = scope.course.principal.id
    previous = (await _last_reviews(db, user_id, [card_id])).get(card_id)
    now = now_utc()
    state = (
        CardState(previous.interval_days, previous.ease, previous.reps)
        if previous is not None
        else None
    )
    next_due = schedule(state, body.rating, now)
    db.add(
        FlashcardReview(
            user_id=user_id,
            flashcard_id=card_id,
            rating=body.rating,
            reviewed_at=now,
            due_at=next_due.due_at,
            interval_days=next_due.interval_days,
            ease=next_due.ease,
            reps=next_due.reps,
        )
    )
    await db.commit()
    return ReviewOut(
        card_id=card_id,
        rating=body.rating,
        due_at=next_due.due_at,
        interval_days=next_due.interval_days,
    )
