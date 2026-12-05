"""Imports every model so `Base.metadata` is complete (Alembic, tests)."""

from lecture_assistant.analytics.models import AnalyticsEvent, UserSession
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.auth.models import Invitation, User, UserRole
from lecture_assistant.core.models import Institution, Language, SystemSetting
from lecture_assistant.courses.models import Course, CourseEnrollment, CourseTeacher
from lecture_assistant.lectures.models import Lecture

__all__ = [
    "AnalyticsEvent",
    "AuditLog",
    "Course",
    "CourseEnrollment",
    "CourseTeacher",
    "Institution",
    "Invitation",
    "Language",
    "Lecture",
    "SystemSetting",
    "User",
    "UserRole",
    "UserSession",
]
