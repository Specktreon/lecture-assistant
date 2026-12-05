"""Lecture request and response bodies."""

import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

from lecture_assistant.lectures.models import LectureStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
LanguageCode = Annotated[str, Field(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$", max_length=12)]


class LectureViewer(BaseModel):
    can_manage: bool


class LectureOut(BaseModel):
    id: uuid.UUID
    course_id: uuid.UUID
    course_title: str
    title: str
    description: str
    scheduled_start: datetime
    scheduled_end: datetime | None
    source_language: str
    status: LectureStatus
    viewer: LectureViewer
    # Staff only: the token in the lecture link. Null for students.
    invite_token: str | None
    created_at: datetime


class LectureList(BaseModel):
    items: list[LectureOut]


def _check_times(start: datetime | None, end: datetime | None) -> None:
    if start is not None and end is not None and end <= start:
        raise ValueError("scheduled_end must be after scheduled_start")


class CreateLectureRequest(BaseModel):
    title: Title
    description: Description = ""
    scheduled_start: AwareDatetime
    scheduled_end: AwareDatetime | None = None
    source_language: LanguageCode = "fr"

    @model_validator(mode="after")
    def _times(self) -> Self:
        _check_times(self.scheduled_start, self.scheduled_end)
        return self


class UpdateLectureRequest(BaseModel):
    """Absent fields stay as they are. `scheduled_end: null` clears the end time."""

    title: Title | None = None
    description: Description | None = None
    scheduled_start: AwareDatetime | None = None
    scheduled_end: AwareDatetime | None = None
    source_language: LanguageCode | None = None
    status: LectureStatus | None = None  # `scheduled` restores an archived lecture

    @model_validator(mode="after")
    def _times(self) -> Self:
        _check_times(self.scheduled_start, self.scheduled_end)
        return self
