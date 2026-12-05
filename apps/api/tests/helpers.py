"""Small query helpers for API tests."""

from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.models import AnalyticsEvent
from lecture_assistant.audit.models import AuditLog


async def events(db: AsyncSession, name: str | None = None) -> list[AnalyticsEvent]:
    query = select(AnalyticsEvent).order_by(AnalyticsEvent.id)
    if name:
        query = query.where(AnalyticsEvent.event_name == name)
    return list(await db.scalars(query.execution_options(populate_existing=True)))


async def audit(db: AsyncSession, action: str | None = None) -> list[AuditLog]:
    query = select(AuditLog).order_by(AuditLog.id)
    if action:
        query = query.where(AuditLog.action == action)
    return list(await db.scalars(query))


async def scalar(db: AsyncSession, sql: str, **params: Any) -> Any:
    return (await db.execute(text(sql), params)).scalar()
