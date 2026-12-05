"""Course membership lookups, join codes and the course-scoped authorization dependency."""

import secrets
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.deps import get_principal
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import ConflictError, ForbiddenError, NotFoundError
from lecture_assistant.courses.models import (
    Course,
    CourseEnrollment,
    CourseStatus,
    CourseTeacher,
    EnrollmentStatus,
)
from lecture_assistant.policy import Action, CourseAccess, Principal, can, course_visible

# No 0/O, 1/I/L: codes are read aloud and copied from slides.
JOIN_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
JOIN_CODE_LENGTH = 8


class CourseArchivedError(ConflictError):
    code = "course-archived"
    title = "This course is archived"


def new_join_code() -> str:
    return "".join(secrets.choice(JOIN_CODE_ALPHABET) for _ in range(JOIN_CODE_LENGTH))


def normalize_join_code(raw: str) -> str:
    """Accept `abcd-efgh`, spaces and lower case; the stored form is `ABCDEFGH`."""
    return "".join(ch for ch in raw.upper() if ch.isalnum())


async def unique_join_code(db: AsyncSession) -> str:
    while True:  # 31^8 ≈ 8.5e11 codes: a collision is rare, a second one rarer still
        code = new_join_code()
        if await db.scalar(select(Course.id).where(Course.join_code == code)) is None:
            return code


async def course_access(db: AsyncSession, user_id: uuid.UUID, course: Course) -> CourseAccess:
    is_teacher = (
        await db.scalar(
            select(CourseTeacher.user_id).where(
                CourseTeacher.course_id == course.id, CourseTeacher.user_id == user_id
            )
        )
        is not None
    )
    is_enrolled = (
        await db.scalar(
            select(CourseEnrollment.user_id).where(
                CourseEnrollment.course_id == course.id,
                CourseEnrollment.user_id == user_id,
                CourseEnrollment.status == EnrollmentStatus.ACTIVE.value,
            )
        )
        is not None
    )
    return CourseAccess(
        is_teacher=is_teacher,
        is_enrolled=is_enrolled,
        archived=course.status == CourseStatus.ARCHIVED.value,
    )


@dataclass(frozen=True)
class CourseScope:
    course: Course
    access: CourseAccess
    principal: Principal

    def require_writable(self) -> None:
        if self.access.archived:
            raise CourseArchivedError()


async def authorize_course(
    db: AsyncSession, principal: Principal, course: Course | None, action: Action
) -> CourseScope:
    """404 when the user may not know the course exists; 403 when they may see it but
    not do this; otherwise the scope."""
    if course is None:
        raise NotFoundError()
    access = await course_access(db, principal.id, course)
    if not course_visible(principal, access):
        raise NotFoundError()
    if not can(principal, action, access):
        raise ForbiddenError()
    return CourseScope(course=course, access=access, principal=principal)


def course_scope(action: Action) -> Callable[..., Coroutine[Any, Any, CourseScope]]:
    """Dependency for `/courses/{course_id}/...` endpoints performing `action`."""

    async def dependency(
        course_id: uuid.UUID,
        db: DbSession,
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> CourseScope:
        return await authorize_course(db, principal, await db.get(Course, course_id), action)

    dependency.policy_action = action  # type: ignore[attr-defined]
    return dependency
