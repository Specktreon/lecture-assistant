"""Imports every model so `Base.metadata` is complete (Alembic, tests)."""

from lecture_assistant.analytics.models import AnalyticsEvent, UserSession
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.auth.models import Invitation, User, UserRole
from lecture_assistant.core.models import Institution, Language, SystemSetting

__all__ = [
    "AnalyticsEvent",
    "AuditLog",
    "Institution",
    "Invitation",
    "Language",
    "SystemSetting",
    "User",
    "UserRole",
    "UserSession",
]
