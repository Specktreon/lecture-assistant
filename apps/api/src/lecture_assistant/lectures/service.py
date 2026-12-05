"""Lecture-scoped authorization, shared by the lecture and live routers."""

import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.deps import get_principal
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import NotFoundError
from lecture_assistant.courses.models import Course
from lecture_assistant.courses.service import CourseScope, authorize_course
from lecture_assistant.lectures.models import Lecture, LectureStatus
from lecture_assistant.policy import Action, Principal, can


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
