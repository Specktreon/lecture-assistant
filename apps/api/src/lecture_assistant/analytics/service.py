"""Server-side events and app sessions. Callers commit (same transaction as the action)."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import AnalyticsEvent, UserSession
from lecture_assistant.analytics.registry import REGISTRY

SESSION_TIMEOUT = timedelta(minutes=30)
LAST_SEEN_RESOLUTION = timedelta(seconds=60)


def now_utc() -> datetime:
    return datetime.now(UTC)


def record_server_event(
    db: AsyncSession,
    name: str,
    *,
    user_id: uuid.UUID | None,
    properties: dict[str, Any] | None = None,
    session_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    lecture_id: uuid.UUID | None = None,
    occurred_at: datetime | None = None,
) -> None:
    definition = REGISTRY[name]  # KeyError on a typo is a programming error
    props = definition.props.model_validate(properties or {})
    db.add(
        AnalyticsEvent(
            event_id=str(uuid.uuid4()),
            occurred_at=occurred_at or now_utc(),
            event_name=name,
            category=definition.category.value,
            user_id=user_id,
            session_id=session_id,
            course_id=course_id,
            lecture_id=lecture_id,
            properties=props.model_dump(mode="json", by_alias=True, exclude_none=True),
        )
    )


def _close(db: AsyncSession, row: UserSession, at: datetime, reason: str) -> None:
    row.ended_at = at
    row.end_reason = reason
    duration = max(int((at - row.started_at).total_seconds()), 0)
    record_server_event(
        db,
        "session.ended",
        user_id=row.user_id,
        session_id=row.id,
        properties={"reason": reason, "duration_s": duration},
        occurred_at=at,
    )


async def touch_session(
    db: AsyncSession, user_id: uuid.UUID, *, ua_family: str | None = None
) -> uuid.UUID:
    """Extend the user's open session, or close a timed-out one and start a new one."""
    now = now_utc()
    open_session = await db.scalar(
        select(UserSession)
        .where(UserSession.user_id == user_id, UserSession.ended_at.is_(None))
        .with_for_update()
    )
    if open_session is not None:
        idle = now - open_session.last_seen_at
        if idle <= SESSION_TIMEOUT:
            if idle >= LAST_SEEN_RESOLUTION:
                open_session.last_seen_at = now
            return open_session.id
        _close(db, open_session, open_session.last_seen_at, "timeout")
        await db.flush()

    new_id = uuid.uuid4()
    inserted = await db.scalar(
        insert(UserSession)
        .values(id=new_id, user_id=user_id, started_at=now, last_seen_at=now, ua_family=ua_family)
        .on_conflict_do_nothing(index_elements=["user_id"], index_where=text("ended_at is null"))
        .returning(UserSession.id)
    )
    if inserted is None:  # a concurrent request opened it first
        existing = await db.scalar(
            select(UserSession.id).where(
                UserSession.user_id == user_id, UserSession.ended_at.is_(None)
            )
        )
        return existing or new_id
    record_server_event(db, "session.started", user_id=user_id, session_id=new_id, occurred_at=now)
    return new_id


async def end_session(db: AsyncSession, user_id: uuid.UUID) -> None:
    open_session = await db.scalar(
        select(UserSession)
        .where(UserSession.user_id == user_id, UserSession.ended_at.is_(None))
        .with_for_update()
    )
    if open_session is not None:
        _close(db, open_session, now_utc(), "logout")
