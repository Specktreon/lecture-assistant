"""Generated authorization matrix: every endpoint x every kind of user.

`ACCESS` is the single human-written expectation. The test fails when an endpoint is
missing from it, so new endpoints cannot ship without a decision. Course-scoped endpoints
are checked a second time against users with every relation to a real course
(`test_course_matrix`): people who may not know the course get 404, members who may not
do the action get 403.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.core.ratelimit import MemoryRateLimiter
from lecture_assistant.courses.models import Course, CourseEnrollment, CourseTeacher, TeacherRole
from lecture_assistant.courses.service import new_join_code
from lecture_assistant.lectures.models import Lecture
from lecture_assistant.live.models import RecordingSession
from lecture_assistant.policy import Action
from tests.conftest import MakeUser
from tests.sse_support import stream_status


class Access(StrEnum):
    PUBLIC = "public"  # no token
    TOKEN = "token"  # any valid token, even a disabled account (logout, reset, accept)
    USER = "user"  # any active user
    ADMIN = "admin"  # active user with the admin role
    STUDENT = "student"  # active user with the student role
    COURSE_MEMBER = "course-member"  # admin, assigned teacher, enrolled student
    COURSE_STAFF = "course-staff"  # admin, assigned teacher
    COURSE_ADMIN = "course-admin"  # admin only (course members see 403, others 404)


COURSE_SCOPED = (Access.COURSE_MEMBER, Access.COURSE_STAFF, Access.COURSE_ADMIN)


ACCESS: dict[tuple[str, str], Access] = {
    ("GET", "/healthz"): Access.PUBLIC,
    ("GET", "/readyz"): Access.PUBLIC,
    ("POST", "/api/v1/auth/signup"): Access.PUBLIC,
    ("POST", "/api/v1/auth/login"): Access.PUBLIC,
    ("POST", "/api/v1/auth/refresh"): Access.PUBLIC,
    ("POST", "/api/v1/auth/password/forgot"): Access.PUBLIC,
    ("POST", "/api/v1/auth/password/reset"): Access.TOKEN,
    ("POST", "/api/v1/auth/logout"): Access.TOKEN,
    ("POST", "/api/v1/invitations/accept"): Access.TOKEN,
    ("GET", "/api/v1/me"): Access.USER,
    ("PATCH", "/api/v1/me"): Access.USER,
    ("GET", "/api/v1/me/activity"): Access.USER,
    ("GET", "/api/v1/me/export"): Access.USER,
    ("DELETE", "/api/v1/me"): Access.USER,
    ("GET", "/api/v1/languages"): Access.USER,
    ("POST", "/api/v1/events"): Access.USER,
    ("POST", "/api/v1/events/beacon"): Access.USER,  # token in the body
    ("GET", "/api/v1/admin/users"): Access.ADMIN,
    ("PATCH", "/api/v1/admin/users/{user_id}"): Access.ADMIN,
    ("PUT", "/api/v1/admin/users/{user_id}/roles/{role}"): Access.ADMIN,
    ("DELETE", "/api/v1/admin/users/{user_id}/roles/{role}"): Access.ADMIN,
    ("GET", "/api/v1/admin/invitations"): Access.ADMIN,
    ("POST", "/api/v1/admin/invitations"): Access.ADMIN,
    ("GET", "/api/v1/admin/audit-log"): Access.ADMIN,
    ("GET", "/api/v1/admin/analytics/dashboard"): Access.ADMIN,
    ("GET", "/api/v1/admin/settings/retention"): Access.ADMIN,
    ("PUT", "/api/v1/admin/settings/retention"): Access.ADMIN,
    ("GET", "/api/v1/courses"): Access.USER,
    ("POST", "/api/v1/courses"): Access.ADMIN,
    ("POST", "/api/v1/courses/join"): Access.STUDENT,
    ("GET", "/api/v1/courses/{course_id}"): Access.COURSE_MEMBER,
    ("PATCH", "/api/v1/courses/{course_id}"): Access.COURSE_STAFF,
    ("POST", "/api/v1/courses/{course_id}/join-code/rotate"): Access.COURSE_STAFF,
    ("GET", "/api/v1/courses/{course_id}/analytics"): Access.COURSE_STAFF,
    ("GET", "/api/v1/courses/{course_id}/students"): Access.COURSE_STAFF,
    ("DELETE", "/api/v1/courses/{course_id}/students/{user_id}"): Access.COURSE_STAFF,
    ("PUT", "/api/v1/courses/{course_id}/teachers/{user_id}"): Access.COURSE_ADMIN,
    ("DELETE", "/api/v1/courses/{course_id}/teachers/{user_id}"): Access.COURSE_ADMIN,
    ("GET", "/api/v1/courses/{course_id}/lectures"): Access.COURSE_MEMBER,
    ("POST", "/api/v1/courses/{course_id}/lectures"): Access.COURSE_STAFF,
    ("GET", "/api/v1/lectures/{lecture_id}"): Access.COURSE_MEMBER,
    ("PATCH", "/api/v1/lectures/{lecture_id}"): Access.COURSE_STAFF,
    ("DELETE", "/api/v1/lectures/{lecture_id}"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/recording-sessions"): Access.COURSE_STAFF,
    ("GET", "/api/v1/lectures/{lecture_id}/live/state"): Access.COURSE_MEMBER,
    ("GET", "/api/v1/lectures/{lecture_id}/live"): Access.COURSE_MEMBER,
    ("POST", "/api/v1/recording-sessions/{session_id}/ticket"): Access.COURSE_STAFF,
    ("POST", "/api/v1/recording-sessions/{session_id}/pause"): Access.COURSE_STAFF,
    ("POST", "/api/v1/recording-sessions/{session_id}/resume"): Access.COURSE_STAFF,
    ("POST", "/api/v1/recording-sessions/{session_id}/stop"): Access.COURSE_STAFF,
    # Students get 404 until the transcript is published (allowed, so not 401/403).
    ("GET", "/api/v1/lectures/{lecture_id}/transcript"): Access.COURSE_MEMBER,
    ("PATCH", "/api/v1/lectures/{lecture_id}/transcript/segments/{seq}"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/transcript/publish"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/transcript/unpublish"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/transcript/reprocess"): Access.COURSE_STAFF,
    ("DELETE", "/api/v1/lectures/{lecture_id}/audio"): Access.COURSE_STAFF,
    # Students get 404 until the materials are published (allowed, so not 401/403).
    ("GET", "/api/v1/lectures/{lecture_id}/materials"): Access.COURSE_MEMBER,
    ("PUT", "/api/v1/lectures/{lecture_id}/materials/notes"): Access.COURSE_STAFF,
    ("PUT", "/api/v1/lectures/{lecture_id}/materials/summary"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/materials/publish"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/materials/unpublish"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/materials/regenerate"): Access.COURSE_STAFF,
    ("POST", "/api/v1/lectures/{lecture_id}/flashcards"): Access.COURSE_STAFF,
    ("PATCH", "/api/v1/lectures/{lecture_id}/flashcards/{card_id}"): Access.COURSE_STAFF,
    ("GET", "/api/v1/lectures/{lecture_id}/flashcards/study"): Access.COURSE_MEMBER,
    ("POST", "/api/v1/lectures/{lecture_id}/flashcards/{card_id}/reviews"): Access.COURSE_MEMBER,
    # Uploaded recordings and slides (Milestone L).
    ("POST", "/api/v1/lectures/{lecture_id}/uploads"): Access.COURSE_STAFF,
    ("PUT", "/api/v1/lectures/{lecture_id}/uploads/{session_id}/chunks/{index}"): (
        Access.COURSE_STAFF
    ),
    ("POST", "/api/v1/lectures/{lecture_id}/uploads/{session_id}/complete"): Access.COURSE_STAFF,
    ("DELETE", "/api/v1/lectures/{lecture_id}/uploads/{session_id}"): Access.COURSE_STAFF,
    ("PUT", "/api/v1/lectures/{lecture_id}/slides"): Access.COURSE_STAFF,
    ("DELETE", "/api/v1/lectures/{lecture_id}/slides"): Access.COURSE_STAFF,
    # Students get 404 until the materials are published (allowed, so not 401/403).
    ("GET", "/api/v1/lectures/{lecture_id}/slides"): Access.COURSE_MEMBER,
    ("GET", "/api/v1/lectures/{lecture_id}/slides/file"): Access.COURSE_MEMBER,
    # The signed path is the authorization (issued to course staff only).
    ("GET", "/api/v1/audio/{token}"): Access.PUBLIC,
    # Any user may try a link; only course members get the lecture (course matrix).
    ("GET", "/api/v1/lectures/by-token/{token}"): Access.USER,
}

# In the course matrix the lecture link behaves like the lecture it opens.
COURSE_MATRIX_OVERRIDES = {("GET", "/api/v1/lectures/by-token/{token}"): Access.COURSE_MEMBER}

# name -> (roles, status); None means no token at all.
PRINCIPALS: dict[str, tuple[tuple[Role, ...], UserStatus] | None] = {
    "anonymous": None,
    "no_role": ((), UserStatus.ACTIVE),
    "student": ((Role.STUDENT,), UserStatus.ACTIVE),
    "teacher": ((Role.TEACHER,), UserStatus.ACTIVE),
    "admin": ((Role.ADMIN,), UserStatus.ACTIVE),
    "student_teacher": ((Role.STUDENT, Role.TEACHER), UserStatus.ACTIVE),
    "teacher_admin": ((Role.TEACHER, Role.ADMIN), UserStatus.ACTIVE),
    "all_roles": ((Role.STUDENT, Role.TEACHER, Role.ADMIN), UserStatus.ACTIVE),
    "disabled_admin": ((Role.ADMIN,), UserStatus.DISABLED),
}


def api_routes(app: FastAPI) -> dict[tuple[str, str], APIRoute]:
    routes: dict[tuple[str, str], APIRoute] = {}
    for context in iter_route_contexts(app.routes):  # resolves included routers
        route = context.original_route
        if isinstance(route, APIRoute) and context.path and context.methods:
            for method in context.methods:
                routes[(method, context.path)] = route
    return routes


def policy_actions(dependant: Dependant) -> set[Action]:
    found: set[Action] = set()
    for dep in dependant.dependencies:
        action = getattr(dep.call, "policy_action", None)
        if action is not None:
            found.add(action)
        found |= policy_actions(dep)
    return found


def expected_status(access: Access, principal: str) -> int | None:
    """None when allowed, else the status code the API must answer. Course-scoped
    endpoints here get random ids, so every active user sees 404."""
    spec = PRINCIPALS[principal]
    if access is Access.PUBLIC:
        return None
    if spec is None:
        return 401
    roles, status = spec
    if access is Access.TOKEN:
        return None
    if status is not UserStatus.ACTIVE:
        return 403
    if access in COURSE_SCOPED:
        return 404
    allowed = {
        Access.USER: True,
        Access.STUDENT: Role.STUDENT in roles,
        Access.ADMIN: Role.ADMIN in roles,
    }[access]
    return None if allowed else 403


def is_ok(response: httpx.Response, expected: int | None) -> bool:
    if expected is None:
        return response.status_code not in (401, 403) and response.status_code < 500
    return response.status_code == expected


def test_every_endpoint_has_an_access_rule(app: FastAPI) -> None:
    assert set(api_routes(app)) == set(ACCESS)


def test_protected_endpoints_declare_matching_policy_action(app: FastAPI) -> None:
    for key, route in api_routes(app).items():
        actions = policy_actions(route.dependant)
        endpoint_action = getattr(route.endpoint, "policy_action", None)
        if endpoint_action is not None:  # endpoints that authorize inside (beacon)
            actions.add(endpoint_action)
        access = ACCESS[key]
        if access in (Access.PUBLIC, Access.TOKEN):
            assert actions == set(), key
        else:
            assert len(actions) == 1, key
            admin_only = access in (Access.ADMIN, Access.COURSE_ADMIN)
            assert actions.pop().value.startswith("admin:") == admin_only, key


def _url(path: str, **ids: object) -> str:
    values = {
        "user_id": uuid.uuid4(),
        "course_id": uuid.uuid4(),
        "lecture_id": uuid.uuid4(),
        "session_id": uuid.uuid4(),
        "token": "not-a-token",
        "role": "teacher",
        "seq": 0,
        "card_id": uuid.uuid4(),
    }
    values.update(ids)
    for name, value in values.items():
        path = path.replace("{" + name + "}", str(value))
    return path


@pytest.mark.parametrize("principal", list(PRINCIPALS))
async def test_matrix(
    principal: str,
    app: FastAPI,
    client: httpx.AsyncClient,
    db: Any,
    make_user: MakeUser,
) -> None:
    spec = PRINCIPALS[principal]
    headers: dict[str, str] = {}
    token = ""
    if spec is not None:
        roles, status = spec
        user = await make_user(*roles, status=status)
        headers, token = user.headers, user.token

    failures = []
    for (method, path), access in ACCESS.items():
        app.state.rate_limiter = MemoryRateLimiter()  # isolate from auth rate limits
        if path == "/api/v1/events/beacon":
            beacon = json.dumps({"access_token": token, "events": []})
            response = await client.post(
                path, content=beacon, headers={"Content-Type": "text/plain"}
            )
        else:
            response = await client.request(method, _url(path), headers=headers, json={})
        if not is_ok(response, expected_status(access, principal)):
            failures.append((method, path, access.value, response.status_code))
    assert failures == []


# --- Course matrix ---------------------------------------------------------------------

# name -> (roles, relation to the course). Relations count only with the matching role.
COURSE_PRINCIPALS: dict[str, tuple[tuple[Role, ...], str] | None] = {
    "anonymous": None,
    "disabled_admin": ((Role.ADMIN,), "disabled"),
    "no_role": ((), "none"),
    "outsider_student": ((Role.STUDENT,), "none"),
    "enrolled_student": ((Role.STUDENT,), "enrolled"),
    "removed_student": ((Role.STUDENT,), "removed"),
    "enrolled_without_student_role": ((Role.TEACHER,), "enrolled"),
    "assigned_teacher": ((Role.TEACHER,), "teacher"),
    "assistant_teacher": ((Role.TEACHER,), "assistant"),
    "unassigned_teacher": ((Role.TEACHER,), "none"),
    "assigned_without_teacher_role": ((Role.STUDENT,), "teacher"),
    "student_teacher_enrolled": ((Role.STUDENT, Role.TEACHER), "enrolled"),
    "admin": ((Role.ADMIN,), "none"),
}

VISIBLE = {"enrolled_student", "student_teacher_enrolled", "assigned_teacher", "assistant_teacher"}
STAFF = {"assigned_teacher", "assistant_teacher"}


def course_expected(access: Access, principal: str) -> int | None:
    spec = COURSE_PRINCIPALS[principal]
    if spec is None:
        return 401
    if spec[1] == "disabled":
        return 403
    if principal == "admin":
        return None
    if principal not in VISIBLE:
        return 404
    if access is Access.COURSE_MEMBER or (access is Access.COURSE_STAFF and principal in STAFF):
        return None
    return 403


async def _fresh_course(db: AsyncSession, users: dict[str, uuid.UUID], spare: uuid.UUID) -> Any:
    """A new course with every relation, so earlier requests (archive, remove) don't leak."""
    await db.execute(delete(Course))
    course = Course(title="Matrix", join_code=new_join_code())
    db.add(course)
    await db.flush()
    for name, user_id in users.items():
        spec = COURSE_PRINCIPALS[name]
        relation = spec[1] if spec else "none"
        if relation in ("teacher", "assistant"):
            role = TeacherRole.OWNER if relation == "teacher" else TeacherRole.ASSISTANT
            db.add(CourseTeacher(course_id=course.id, user_id=user_id, role=role.value))
        elif relation in ("enrolled", "removed"):
            db.add(
                CourseEnrollment(
                    course_id=course.id,
                    user_id=user_id,
                    status=relation.replace("enrolled", "active"),
                )
            )
    db.add(CourseEnrollment(course_id=course.id, user_id=spare))
    lecture = Lecture(
        course_id=course.id,
        title="Lecture",
        scheduled_start=datetime.now(UTC) + timedelta(days=1),
        source_language="fr",
        invite_token=uuid.uuid4().hex,
    )
    db.add(lecture)
    await db.flush()
    recording = RecordingSession(
        lecture_id=lecture.id,
        consent_confirmed_at=datetime.now(UTC),
        asr_provider="replay",
        language="fr",
        gaps=[],
    )
    db.add(recording)
    await db.commit()
    return course, lecture, recording


async def test_course_matrix(
    app: FastAPI, client: httpx.AsyncClient, db: AsyncSession, make_user: MakeUser
) -> None:
    users: dict[str, uuid.UUID] = {}
    headers: dict[str, dict[str, str]] = {"anonymous": {}}
    for name, spec in COURSE_PRINCIPALS.items():
        if spec is None:
            continue
        roles, relation = spec
        status = UserStatus.DISABLED if relation == "disabled" else UserStatus.ACTIVE
        user = await make_user(*roles, status=status)
        users[name], headers[name] = user.id, user.headers
    spare_student = await make_user(Role.STUDENT)
    spare_teacher = await make_user(Role.TEACHER)

    routes = {**ACCESS, **COURSE_MATRIX_OVERRIDES}
    failures = []
    for (method, path), access in routes.items():
        if access not in COURSE_SCOPED:
            continue
        for principal in COURSE_PRINCIPALS:
            app.state.rate_limiter = MemoryRateLimiter()
            course, lecture, recording = await _fresh_course(db, users, spare_student.id)
            target = spare_teacher.id if "/teachers/" in path else spare_student.id
            url = _url(
                path,
                course_id=course.id,
                lecture_id=lecture.id,
                session_id=recording.id,
                token=lecture.invite_token,
                user_id=target,
            )
            response = (
                await stream_status(app, url, headers[principal])
                if path.endswith("/live")
                else await client.request(method, url, headers=headers[principal], json={})
            )
            if not is_ok(response, course_expected(access, principal)):
                failures.append((method, path, principal, response.status_code))
    assert failures == []
