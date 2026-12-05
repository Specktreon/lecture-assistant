"""Course request and response bodies."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, StringConstraints

from lecture_assistant.courses.models import CourseStatus, EnrollmentStatus, JoinedVia, TeacherRole

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortCode = Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class TeacherOut(BaseModel):
    id: uuid.UUID
    full_name: str
    role: TeacherRole


class NextLecture(BaseModel):
    id: uuid.UUID
    title: str
    scheduled_start: datetime


class CourseViewer(BaseModel):
    """What the signed-in user may do here, so the interface can hide controls."""

    is_teacher: bool
    is_enrolled: bool
    can_manage: bool
    is_admin: bool


class CourseOut(BaseModel):
    id: uuid.UUID
    title: str
    code: str
    description: str
    status: CourseStatus
    teachers: list[TeacherOut]
    next_lecture: NextLecture | None
    viewer: CourseViewer
    # Staff only (teachers of this course, admins); null for students.
    join_code: str | None
    join_enabled: bool | None
    student_count: int | None
    created_at: datetime


class CourseList(BaseModel):
    items: list[CourseOut]


class CreateCourseRequest(BaseModel):
    title: Title
    code: ShortCode = ""
    description: Description = ""


class UpdateCourseRequest(BaseModel):
    title: Title | None = None
    code: ShortCode | None = None
    description: Description | None = None
    join_enabled: bool | None = None
    status: CourseStatus | None = None  # admins only


class JoinCourseRequest(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=20)]


class AssignTeacherRequest(BaseModel):
    role: TeacherRole = TeacherRole.OWNER


class StudentOut(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    status: EnrollmentStatus
    joined_via: JoinedVia
    enrolled_at: datetime


class Roster(BaseModel):
    items: list[StudentOut]
