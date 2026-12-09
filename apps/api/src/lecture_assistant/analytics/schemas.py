"""Response shapes for the admin dashboard and the student's own activity."""

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class Out(BaseModel):
    """Fields with defaults are still always present in responses."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Kpis(Out):
    active_users_7d: int
    active_users_30d: int
    live_hours: float
    materials_published: int
    ai_success_rate: float | None


class Week(Out):
    week_start: date
    registrations: int
    active_users: float  # average daily active users that week
    live_hours: float
    flashcard_reviews: int
    lectures_recorded: int


class UserStats(Out):
    total: int
    registrations: int
    average_session_minutes: float | None
    failed_login_rate: float | None


class MaterialStats(Out):
    notes_opened: int
    notes_read: int
    notes_read_rate: float | None
    summaries_viewed: int
    transcript_views: int
    flashcards_opened: int


class LearningStats(Out):
    flashcard_reviews: int
    reviews_per_active_student: float | None  # per active student-day
    decks_completed: int
    return_rate_7d: float | None


class TeacherStats(Out):
    lectures_recorded: int
    recording_hours: float
    transcripts_published: int
    median_publish_lag_minutes: float | None
    correction_rate: float | None  # % of final-transcript words a teacher changed
    recording_gaps: int


class LanguageRow(Out):
    language: str
    live_viewers: int
    switches_to: int


class JobRow(Out):
    kind: str
    succeeded: int
    failed: int
    success_rate: float | None
    median_seconds: float | None


class AiStats(Out):
    jobs: list[JobRow]
    input_tokens: int
    output_tokens: int


class CourseRow(Out):
    course_id: uuid.UUID
    title: str
    active_users: int  # sum of daily active users
    live_hours: float
    notes_read: int
    flashcard_reviews: int


class LectureRow(Out):
    lecture_id: uuid.UUID
    course_title: str
    title: str
    opens: int
    live_viewers: int
    live_peak: int
    attendance_rate: float | None  # share of enrolled students who watched live
    notes_opened: int
    flashcard_reviews: int


class AnalyticsDashboard(Out):
    from_day: date
    to_day: date
    computed_at: datetime | None
    kpis: Kpis
    weeks: list[Week]
    users: UserStats
    materials: MaterialStats
    learning: LearningStats
    teachers: TeacherStats
    languages: list[LanguageRow]
    ai: AiStats
    top_courses: list[CourseRow]
    top_lectures: list[LectureRow]


class ActivityDay(Out):
    day: date
    live_minutes: float
    notes_read: int
    flashcard_reviews: int


class ActivityCourse(Out):
    course_id: uuid.UUID
    title: str
    lectures_attended: int
    live_minutes: float
    notes_read: int
    flashcard_reviews: int


class MyActivity(Out):
    live_minutes: float
    lectures_attended: int
    notes_read: int
    flashcard_reviews: int
    cards_due: int
    streak_days: int
    days: list[ActivityDay]
    courses: list[ActivityCourse]


class CourseWeek(Out):
    week_start: date
    active_users: float  # average daily active users that week
    live_hours: float
    notes_read: int
    flashcard_reviews: int


class CourseLectureRow(Out):
    """One lecture of the course. Student figures are null when fewer than
    `CourseAnalytics.min_group` students were counted (`enough_data` is false)."""

    lecture_id: uuid.UUID
    title: str
    scheduled_start: datetime
    enough_data: bool
    opens: int | None
    live_viewers: int | None  # sum of daily distinct viewers
    live_peak: int | None
    attendance_rate: float | None
    notes_opened: int | None
    notes_read: int | None
    flashcard_reviews: int | None
    # The teacher's own work, always shown.
    publish_lag_minutes: float | None


class CourseAnalytics(Out):
    """Course figures for its teachers, from the rollups (ADR 0029). Nothing about
    students is shown for a course with fewer than `min_group` enrolled students."""

    course_id: uuid.UUID
    from_day: date
    to_day: date
    computed_at: datetime | None
    min_group: int
    enrolled_students: int
    enough_students: bool
    live_hours: float | None
    notes_read: int | None
    flashcard_reviews: int | None
    decks_completed: int | None
    weeks: list[CourseWeek]
    lectures: list[CourseLectureRow]
