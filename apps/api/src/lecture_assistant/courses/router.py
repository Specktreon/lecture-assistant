"""Courses: list, create, read, update, join by code, join code, roster, teachers.

Course-scoped endpoints answer 404 to anyone outside the course (blueprint section 9).
Every change writes an `audit_log` row in the same transaction.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc, record_server_event
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.deps import authorize
from lecture_assistant.auth.models import Role, User, UserRole
from lecture_assistant.core.deps import DbSession, RateLimiterDep
from lecture_assistant.core.errors import ConflictError, ForbiddenError, NotFoundError
from lecture_assistant.core.ratelimit import enforce
from lecture_assistant.courses.models import (
    Course,
    CourseEnrollment,
    CourseStatus,
    CourseTeacher,
    EnrollmentStatus,
    JoinedVia,
    TeacherRole,
)
from lecture_assistant.courses.schemas import (
    AssignTeacherRequest,
    CourseList,
    CourseOut,
    CourseViewer,
    CreateCourseRequest,
    JoinCourseRequest,
    NextLecture,
    Roster,
    StudentOut,
    TeacherOut,
    UpdateCourseRequest,
)
from lecture_assistant.courses.service import (
    CourseScope,
    course_access,
    course_scope,
    normalize_join_code,
    unique_join_code,
)
from lecture_assistant.lectures.models import Lecture, LectureStatus
from lecture_assistant.policy import Action, CourseAccess, Principal, can

JOIN_RATE_LIMIT = 10  # attempts per user per minute: join codes must not be guessable

router = APIRouter(prefix="/api/v1", tags=["courses"])


class InvalidJoinCodeError(NotFoundError):
    code = "invalid-join-code"
    title = "No open course has this code"


class NotATeacherError(ConflictError):
    code = "not-a-teacher"
    title = "This user does not have the teacher role"


async def course_views(
    db: AsyncSession, principal: Principal, pairs: list[tuple[Course, CourseAccess]]
) -> list[CourseOut]:
    """Build responses for several courses with one query per related table."""
    ids = [course.id for course, _ in pairs]
    if not ids:
        return []
    teachers: dict[uuid.UUID, list[TeacherOut]] = {i: [] for i in ids}
    rows = await db.execute(
        select(CourseTeacher.course_id, CourseTeacher.role, User.id, User.full_name)
        .join(User, User.id == CourseTeacher.user_id)
        .where(CourseTeacher.course_id.in_(ids))
        .order_by(CourseTeacher.assigned_at)
    )
    for course_id, role, user_id, full_name in rows:
        teachers[course_id].append(
            TeacherOut(id=user_id, full_name=full_name, role=TeacherRole(role))
        )

    counts = dict(
        (
            await db.execute(
                select(CourseEnrollment.course_id, func.count())
                .where(
                    CourseEnrollment.course_id.in_(ids),
                    CourseEnrollment.status == EnrollmentStatus.ACTIVE.value,
                )
                .group_by(CourseEnrollment.course_id)
            )
        ).all()
    )

    upcoming = (
        select(Lecture)
        .where(
            Lecture.course_id.in_(ids),
            Lecture.status == LectureStatus.SCHEDULED.value,
            Lecture.scheduled_start >= now_utc(),
        )
        .order_by(Lecture.course_id, Lecture.scheduled_start)
        .ext(distinct_on(Lecture.course_id))
    )
    next_by_course = {lec.course_id: lec for lec in await db.scalars(upcoming)}

    views = []
    for course, access in pairs:
        manage = can(principal, Action.COURSE_UPDATE, access)
        nxt = next_by_course.get(course.id)
        views.append(
            CourseOut(
                id=course.id,
                title=course.title,
                code=course.code,
                description=course.description,
                status=CourseStatus(course.status),
                teachers=teachers[course.id],
                next_lecture=NextLecture(
                    id=nxt.id, title=nxt.title, scheduled_start=nxt.scheduled_start
                )
                if nxt
                else None,
                viewer=CourseViewer(
                    is_teacher=access.is_teacher,
                    is_enrolled=access.is_enrolled,
                    can_manage=manage,
                    is_admin=principal.has(Role.ADMIN),
                ),
                join_code=course.join_code if manage else None,
                join_enabled=course.join_enabled if manage else None,
                student_count=counts.get(course.id, 0) if manage else None,
                created_at=course.created_at,
            )
        )
    return views


async def _view(db: AsyncSession, scope: CourseScope) -> CourseOut:
    await db.refresh(scope.course)
    access = await course_access(db, scope.principal.id, scope.course)
    return (await course_views(db, scope.principal, [(scope.course, access)]))[0]


@router.get("/courses", operation_id="listCourses")
async def list_courses(
    db: DbSession,
    principal: Annotated[Principal, Depends(authorize(Action.COURSES_LIST))],
    course_status: Annotated[CourseStatus, Query(alias="status")] = CourseStatus.ACTIVE,
) -> CourseList:
    """Courses I teach or am enrolled in; every course for admins."""
    query = select(Course).where(Course.status == course_status.value)
    if not principal.has(Role.ADMIN):
        mine = []
        if principal.has(Role.TEACHER):
            mine.append(
                Course.id.in_(
                    select(CourseTeacher.course_id).where(CourseTeacher.user_id == principal.id)
                )
            )
        if principal.has(Role.STUDENT) and course_status is CourseStatus.ACTIVE:
            mine.append(
                Course.id.in_(
                    select(CourseEnrollment.course_id).where(
                        CourseEnrollment.user_id == principal.id,
                        CourseEnrollment.status == EnrollmentStatus.ACTIVE.value,
                    )
                )
            )
        if not mine:
            return CourseList(items=[])
        query = query.where(or_(*mine))
    courses = list(await db.scalars(query.order_by(func.lower(Course.title))))
    pairs = [(c, await course_access(db, principal.id, c)) for c in courses]
    return CourseList(items=await course_views(db, principal, pairs))


@router.post("/courses", status_code=status.HTTP_201_CREATED, operation_id="createCourse")
async def create_course(
    body: CreateCourseRequest,
    db: DbSession,
    admin: Annotated[Principal, Depends(authorize(Action.COURSES_CREATE))],
) -> CourseOut:
    course = Course(
        title=body.title,
        code=body.code,
        description=body.description,
        join_code=await unique_join_code(db),
        created_by=admin.id,
    )
    db.add(course)
    await db.flush()
    record_audit(
        db,
        actor_id=admin.id,
        action="course.created",
        target_type="course",
        target_id=course.id,
        after={"title": course.title, "code": course.code},
    )
    await db.commit()
    access = await course_access(db, admin.id, course)
    return (await course_views(db, admin, [(course, access)]))[0]


@router.post("/courses/join", operation_id="joinCourse")
async def join_course(
    body: JoinCourseRequest,
    db: DbSession,
    limiter: RateLimiterDep,
    student: Annotated[Principal, Depends(authorize(Action.COURSES_JOIN))],
) -> CourseOut:
    """Join an open course with its code. A student who was removed can join again;
    teachers rotate the code to stop that (ADR 0014)."""
    await enforce(limiter, f"join:{student.id}", JOIN_RATE_LIMIT)
    course = await db.scalar(
        select(Course).where(
            Course.join_code == normalize_join_code(body.code),
            Course.join_enabled.is_(True),
            Course.status == CourseStatus.ACTIVE.value,
        )
    )
    if course is None:
        raise InvalidJoinCodeError()
    enrollment = await db.get(CourseEnrollment, (course.id, student.id))
    if enrollment is None or enrollment.status != EnrollmentStatus.ACTIVE.value:
        rejoin = enrollment is not None
        if enrollment is None:
            db.add(
                CourseEnrollment(
                    course_id=course.id, user_id=student.id, joined_via=JoinedVia.CODE.value
                )
            )
        else:
            enrollment.status = EnrollmentStatus.ACTIVE.value
            enrollment.joined_via = JoinedVia.CODE.value
            enrollment.enrolled_at = now_utc()
            enrollment.removed_at = None
            enrollment.removed_by = None
        record_audit(
            db,
            actor_id=student.id,
            action="enrollment.joined",
            target_type="course",
            target_id=course.id,
            after={"user_id": str(student.id), "via": "code", "rejoin": rejoin},
        )
        record_server_event(
            db, "course.joined", user_id=student.id, course_id=course.id, properties={"via": "code"}
        )
        await db.commit()
    access = await course_access(db, student.id, course)
    return (await course_views(db, student, [(course, access)]))[0]


@router.get("/courses/{course_id}", operation_id="getCourse")
async def get_course(
    db: DbSession, scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_READ))]
) -> CourseOut:
    return (await course_views(db, scope.principal, [(scope.course, scope.access)]))[0]


@router.patch("/courses/{course_id}", operation_id="updateCourse")
async def update_course(
    body: UpdateCourseRequest,
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_UPDATE))],
) -> CourseOut:
    course = scope.course
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "status" in changes:
        if not can(scope.principal, Action.COURSE_ARCHIVE, scope.access):
            raise ForbiddenError()
    else:
        scope.require_writable()  # an archived course is read-only until restored
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for field, value in changes.items():
        stored = value.value if isinstance(value, CourseStatus) else value
        if getattr(course, field) != stored:
            before[field] = getattr(course, field)
            after[field] = stored
            setattr(course, field, stored)
    if after:
        record_audit(
            db,
            actor_id=scope.principal.id,
            action="course.updated",
            target_type="course",
            target_id=course.id,
            before=before,
            after=after,
        )
        await db.commit()
    return await _view(db, scope)


@router.post("/courses/{course_id}/join-code/rotate", operation_id="rotateJoinCode")
async def rotate_join_code(
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_JOIN_CODE_MANAGE))],
) -> CourseOut:
    """Issue a new code; the old one stops working at once."""
    scope.require_writable()
    scope.course.join_code = await unique_join_code(db)
    record_audit(
        db,
        actor_id=scope.principal.id,
        action="course.join_code_rotated",
        target_type="course",
        target_id=scope.course.id,
    )
    await db.commit()
    return await _view(db, scope)


@router.get("/courses/{course_id}/students", operation_id="listCourseStudents")
async def list_students(
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_ROSTER_READ))],
    include_removed: bool = False,
) -> Roster:
    query = (
        select(CourseEnrollment, User)
        .join(User, User.id == CourseEnrollment.user_id)
        .where(CourseEnrollment.course_id == scope.course.id)
        .order_by(func.lower(User.full_name), func.lower(User.email))
    )
    if not include_removed:
        query = query.where(CourseEnrollment.status == EnrollmentStatus.ACTIVE.value)
    rows = await db.execute(query)
    return Roster(
        items=[
            StudentOut(
                id=user.id,
                full_name=user.full_name,
                email=user.email,
                status=EnrollmentStatus(enr.status),
                joined_via=JoinedVia(enr.joined_via),
                enrolled_at=enr.enrolled_at,
            )
            for enr, user in rows
        ]
    )


@router.delete(
    "/courses/{course_id}/students/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removeCourseStudent",
)
async def remove_student(
    user_id: uuid.UUID,
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_STUDENT_REMOVE))],
) -> Response:
    scope.require_writable()
    enrollment = await db.get(CourseEnrollment, (scope.course.id, user_id))
    if enrollment is None:
        raise NotFoundError()
    if enrollment.status == EnrollmentStatus.ACTIVE.value:
        enrollment.status = EnrollmentStatus.REMOVED.value
        enrollment.removed_at = now_utc()
        enrollment.removed_by = scope.principal.id
        record_audit(
            db,
            actor_id=scope.principal.id,
            action="enrollment.removed",
            target_type="course",
            target_id=scope.course.id,
            before={"user_id": str(user_id), "status": "active"},
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/courses/{course_id}/teachers/{user_id}", operation_id="assignCourseTeacher")
async def assign_teacher(
    user_id: uuid.UUID,
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_TEACHERS_MANAGE))],
    body: AssignTeacherRequest | None = None,
) -> CourseOut:
    role = (body or AssignTeacherRequest()).role
    if await db.get(User, user_id) is None:
        raise NotFoundError()
    if await db.get(UserRole, (user_id, Role.TEACHER.value)) is None:
        raise NotATeacherError()
    row = await db.get(CourseTeacher, (scope.course.id, user_id))
    if row is None or row.role != role.value:
        before = {"user_id": str(user_id), "role": row.role} if row else None
        if row is None:
            db.add(
                CourseTeacher(
                    course_id=scope.course.id,
                    user_id=user_id,
                    role=role.value,
                    assigned_by=scope.principal.id,
                )
            )
        else:
            row.role = role.value
        record_audit(
            db,
            actor_id=scope.principal.id,
            action="course.teacher_assigned",
            target_type="course",
            target_id=scope.course.id,
            before=before,
            after={"user_id": str(user_id), "role": role.value},
        )
        await db.commit()
    return await _view(db, scope)


@router.delete("/courses/{course_id}/teachers/{user_id}", operation_id="unassignCourseTeacher")
async def unassign_teacher(
    user_id: uuid.UUID,
    db: DbSession,
    scope: Annotated[CourseScope, Depends(course_scope(Action.COURSE_TEACHERS_MANAGE))],
) -> CourseOut:
    row = await db.get(CourseTeacher, (scope.course.id, user_id))
    if row is not None:
        await db.delete(row)
        record_audit(
            db,
            actor_id=scope.principal.id,
            action="course.teacher_unassigned",
            target_type="course",
            target_id=scope.course.id,
            before={"user_id": str(user_id), "role": row.role},
        )
        await db.commit()
    return await _view(db, scope)
