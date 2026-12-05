"""Lectures: list and create inside a course, read, update, archive, resolve a link.

A lecture link never enrolls anyone: people outside the course get 404 and the web app
offers the join-with-code page (blueprint section 9).
"""

import secrets
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import record_server_event
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.deps import authorize, get_principal
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import AppError, ConflictError, NotFoundError
from lecture_assistant.core.models import Language
from lecture_assistant.courses.models import Course
from lecture_assistant.courses.service import CourseScope, authorize_course, course_scope
from lecture_assistant.lectures.models import Lecture, LectureStatus
from lecture_assistant.lectures.schemas import (
    CreateLectureRequest,
    LectureList,
    LectureOut,
    LectureViewer,
    UpdateLectureRequest,
)
from lecture_assistant.policy import Action, Principal, can

router = APIRouter(prefix="/api/v1", tags=["lectures"])


class UnknownLanguageError(AppError):
    status = 422
    code = "unknown-language"
    title = "This language is not available"


class InvalidScheduleError(AppError):
    status = 422
    code = "invalid-schedule"
    title = "The lecture must end after it starts"


class LectureArchivedError(ConflictError):
    code = "lecture-archived"
    title = "This lecture is archived"


@dataclass(frozen=True)
class LectureScope:
    lecture: Lecture
    course: CourseScope

    @property
    def manage(self) -> bool:
        return can(self.course.principal, Action.LECTURE_UPDATE, self.course.access)


async def authorize_lecture(
    db: AsyncSession, principal: Principal, lecture: Lecture | None, action: Action
) -> LectureScope:
    """Same 404/403 rule as courses; archived lectures are hidden from non-staff."""
    if lecture is None:
        raise NotFoundError()
    course_scope_ = await authorize_course(
        db, principal, await db.get(Course, lecture.course_id), action
    )
    scope = LectureScope(lecture=lecture, course=course_scope_)
    if lecture.status == LectureStatus.ARCHIVED.value and not scope.manage:
        raise NotFoundError()
    return scope


def lecture_scope(action: Action) -> Callable[..., Coroutine[Any, Any, LectureScope]]:
    """Dependency for `/lectures/{lecture_id}` endpoints performing `action`."""

    async def dependency(
        lecture_id: uuid.UUID,
        db: DbSession,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> LectureScope:
        return await authorize_lecture(db, principal, await db.get(Lecture, lecture_id), action)

    dependency.policy_action = action  # type: ignore[attr-defined]
    return dependency


def lecture_view(lecture: Lecture, course: Course, manage: bool) -> LectureOut:
    return LectureOut(
        id=lecture.id,
        course_id=lecture.course_id,
        course_title=course.title,
        title=lecture.title,
        description=lecture.description,
        scheduled_start=lecture.scheduled_start,
        scheduled_end=lecture.scheduled_end,
        source_language=lecture.source_language,
        status=LectureStatus(lecture.status),
        viewer=LectureViewer(can_manage=manage),
        invite_token=lecture.invite_token if manage else None,
        created_at=lecture.created_at,
    )


async def _require_language(db: AsyncSession, code: str) -> None:
    if await db.get(Language, code) is None:
        raise UnknownLanguageError()


async def unique_invite_token(db: AsyncSession) -> str:
    while True:
        token = secrets.token_urlsafe(16)
        if await db.scalar(select(Lecture.id).where(Lecture.invite_token == token)) is None:
            return token


@router.get("/courses/{course_id}/lectures", operation_id="listCourseLectures")
async def list_lectures(
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.LECTURES_LIST))],
    include_archived: bool = False,
) -> LectureList:
    """Lectures by start time. Archived ones only for course staff who ask for them."""
    manage = can(scope.principal, Action.LECTURE_UPDATE, scope.access)
    query = select(Lecture).where(Lecture.course_id == scope.course.id)
    if not (include_archived and manage):
        query = query.where(Lecture.status == LectureStatus.SCHEDULED.value)
    lectures = await db.scalars(query.order_by(Lecture.scheduled_start, Lecture.created_at))
    return LectureList(items=[lecture_view(lec, scope.course, manage) for lec in lectures])


@router.post(
    "/courses/{course_id}/lectures",
    status_code=status.HTTP_201_CREATED,
    operation_id="createLecture",
)
async def create_lecture(
    body: CreateLectureRequest,
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.LECTURE_CREATE))],
) -> LectureOut:
    scope.require_writable()
    await _require_language(db, body.source_language)
    lecture = Lecture(
        course_id=scope.course.id,
        title=body.title,
        description=body.description,
        scheduled_start=body.scheduled_start,
        scheduled_end=body.scheduled_end,
        source_language=body.source_language,
        invite_token=await unique_invite_token(db),
        created_by=scope.principal.id,
    )
    db.add(lecture)
    await db.flush()
    record_audit(
        db,
        actor_id=scope.principal.id,
        action="lecture.created",
        target_type="lecture",
        target_id=lecture.id,
        after={"course_id": str(scope.course.id), "title": lecture.title},
    )
    record_server_event(
        db,
        "lecture.created",
        user_id=scope.principal.id,
        course_id=scope.course.id,
        lecture_id=lecture.id,
    )
    await db.commit()
    await db.refresh(lecture)
    return lecture_view(lecture, scope.course, manage=True)


@router.get("/lectures/by-token/{token}", operation_id="resolveLectureLink")
async def resolve_link(
    token: str,
    db: DbSession,
    principal: Annotated[Principal, Depends(authorize(Action.LECTURE_RESOLVE_LINK))],
) -> LectureOut:
    """Open a lecture from its link. Only course members get it; the link never enrolls."""
    lecture = await db.scalar(select(Lecture).where(Lecture.invite_token == token[:64]))
    scope = await authorize_lecture(db, principal, lecture, Action.LECTURE_READ)
    return lecture_view(scope.lecture, scope.course.course, scope.manage)


@router.get("/lectures/{lecture_id}", operation_id="getLecture")
async def get_lecture(
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_READ))],
) -> LectureOut:
    return lecture_view(scope.lecture, scope.course.course, scope.manage)


@router.patch("/lectures/{lecture_id}", operation_id="updateLecture")
async def update_lecture(
    body: UpdateLectureRequest,
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_UPDATE))],
) -> LectureOut:
    scope.course.require_writable()
    lecture = scope.lecture
    changes = body.model_dump(exclude_unset=True)
    for key in ("title", "description", "scheduled_start", "source_language", "status"):
        if key in changes and changes[key] is None:
            del changes[key]  # null means "leave as is" except for scheduled_end
    if "status" not in changes and lecture.status == LectureStatus.ARCHIVED.value:
        raise LectureArchivedError()
    if "source_language" in changes:
        await _require_language(db, changes["source_language"])
    start = changes.get("scheduled_start", lecture.scheduled_start)
    end = changes.get("scheduled_end", lecture.scheduled_end)
    if end is not None and end <= start:
        raise InvalidScheduleError()
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for field, value in changes.items():
        stored = value.value if isinstance(value, LectureStatus) else value
        if getattr(lecture, field) != stored:
            before[field] = _plain(getattr(lecture, field))
            after[field] = _plain(stored)
            setattr(lecture, field, stored)
    if after:
        record_audit(
            db,
            actor_id=scope.course.principal.id,
            action="lecture.updated",
            target_type="lecture",
            target_id=lecture.id,
            before=before,
            after=after,
        )
        await db.commit()
        await db.refresh(lecture)
    return lecture_view(lecture, scope.course.course, manage=True)


@router.delete(
    "/lectures/{lecture_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="archiveLecture",
)
async def archive_lecture(
    db: DbSession,
    scope: Annotated[LectureScope, Depends(lecture_scope(Action.LECTURE_ARCHIVE))],
) -> Response:
    """Archive (soft delete): hidden from students, restorable by staff."""
    scope.course.require_writable()
    if scope.lecture.status != LectureStatus.ARCHIVED.value:
        scope.lecture.status = LectureStatus.ARCHIVED.value
        record_audit(
            db,
            actor_id=scope.course.principal.id,
            action="lecture.archived",
            target_type="lecture",
            target_id=scope.lecture.id,
            before={"status": "scheduled"},
            after={"status": "archived"},
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _plain(value: object) -> object:
    """JSON-safe audit values (datetimes as ISO strings)."""
    return value.isoformat() if hasattr(value, "isoformat") else value
