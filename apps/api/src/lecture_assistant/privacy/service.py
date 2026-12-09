"""Collect and erase one user's personal data (ADR 0029)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics import activity
from lecture_assistant.analytics.models import AnalyticsEvent
from lecture_assistant.auth.models import Role, User, UserRole, UserStatus

COURSES = """
select c.id, c.title, c.code, 'student' as relation, e.status, e.enrolled_at as since
from course_enrollments e join courses c on c.id = e.course_id where e.user_id = :user
union all
select c.id, c.title, c.code, 'teacher', t.role, t.assigned_at
from course_teachers t join courses c on c.id = t.course_id where t.user_id = :user
order by since
"""

SESSIONS = """
select started_at, last_seen_at, ended_at, end_reason, ua_family from user_sessions
where user_id = :user order by started_at
"""


def _plain(row: dict[str, Any]) -> dict[str, Any]:
    return {
        key: str(value)
        if isinstance(value, uuid.UUID)
        else value.isoformat()
        if isinstance(value, datetime)
        else value
        for key, value in row.items()
    }


async def export_user(db: AsyncSession, user: User, now: datetime) -> dict[str, Any]:
    """Everything the platform stores about `user`, as plain JSON (GDPR access).

    Course content the user created as a teacher (lectures, transcripts, materials)
    belongs to the course, not to the person, and is not included."""
    params = {"user": user.id}
    roles = sorted(await db.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
    data = await activity.export(db, user.id, now)
    return {
        "exported_at": now.isoformat(),
        "profile": _plain(
            {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "preferred_language": user.preferred_language,
                "status": user.status,
                "roles": roles,
                "created_at": user.created_at,
                "last_login_at": user.last_login_at,
            }
        ),
        "courses": [_plain(row._asdict()) for row in await db.execute(text(COURSES), params)],
        "sessions": [_plain(row._asdict()) for row in await db.execute(text(SESSIONS), params)],
        "events": data["events"],
        "flashcard_reviews": data["flashcard_reviews"],
    }


async def is_last_admin(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """True if `user_id` is the only active admin left."""
    admins = list(
        await db.scalars(
            select(UserRole.user_id)
            .join(User, User.id == UserRole.user_id)
            .where(UserRole.role == Role.ADMIN.value, User.status == UserStatus.ACTIVE.value)
        )
    )
    return admins == [user_id]


async def erase_user(db: AsyncSession, user: User) -> None:
    """Delete the user's rows. Enrollments, roles, sessions and flashcard ratings go
    with the `users` row (foreign keys cascade); analytics events are deleted here
    because their foreign key only sets the user to null. Content the user wrote as
    staff stays with its course, with the author set to null. The caller commits."""
    await db.execute(delete(AnalyticsEvent).where(AnalyticsEvent.user_id == user.id))
    await db.delete(user)
    await db.flush()
