"""Imports every model so `Base.metadata` is complete (Alembic, tests)."""

from lecture_assistant.analytics.models import AnalyticsEvent, DailyMetric, UserSession
from lecture_assistant.audit.models import AuditLog
from lecture_assistant.auth.models import Invitation, User, UserRole
from lecture_assistant.core.models import Institution, Language, SystemSetting
from lecture_assistant.courses.models import Course, CourseEnrollment, CourseTeacher
from lecture_assistant.jobs.models import ProcessingJob
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import AudioChunk, Recording, RecordingSession
from lecture_assistant.materials.models import (
    Flashcard,
    FlashcardReview,
    GenerationRun,
    Material,
    MaterialVersion,
)
from lecture_assistant.slides.models import LectureSlides
from lecture_assistant.transcripts.models import Transcript, TranscriptSegment, TranslationUnit

__all__ = [
    "AnalyticsEvent",
    "AudioChunk",
    "AuditLog",
    "Course",
    "CourseEnrollment",
    "CourseTeacher",
    "DailyMetric",
    "Flashcard",
    "FlashcardReview",
    "GenerationRun",
    "Institution",
    "Invitation",
    "Language",
    "Lecture",
    "LectureSlides",
    "Material",
    "MaterialVersion",
    "ProcessingJob",
    "Recording",
    "RecordingSession",
    "SystemSetting",
    "Transcript",
    "TranscriptSegment",
    "TranslationUnit",
    "User",
    "UserRole",
    "UserSession",
]
