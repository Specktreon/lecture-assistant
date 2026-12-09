import uuid

import pytest

from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.policy import RULES, Action, CourseAccess, Principal, can, course_visible


def principal(*roles: Role, status: UserStatus = UserStatus.ACTIVE) -> Principal:
    return Principal(id=uuid.uuid4(), email="u@example.org", roles=frozenset(roles), status=status)


ADMIN_ACTIONS = [a for a in Action if a.value.startswith("admin:")]
USER_ACTIONS = [
    Action.ME_READ,
    Action.ME_UPDATE,
    Action.ME_ACTIVITY_READ,
    Action.ME_EXPORT,
    Action.ME_DELETE,
    Action.LANGUAGES_LIST,
    Action.EVENTS_CREATE,
    Action.COURSES_LIST,
    Action.LECTURE_RESOLVE_LINK,
]
# Need the student role, or a relation to the course (tested below and in the matrix).
SCOPED_ACTIONS = [a for a in Action if a not in ADMIN_ACTIONS and a not in USER_ACTIONS]


def test_every_action_has_a_rule() -> None:
    assert set(RULES) == set(Action)


@pytest.mark.parametrize("action", list(Action))
def test_anonymous_is_denied_everything(action: Action) -> None:
    assert not can(None, action)


@pytest.mark.parametrize("action", list(Action))
def test_disabled_admin_is_denied_everything(action: Action) -> None:
    assert not can(principal(Role.ADMIN, status=UserStatus.DISABLED), action)


@pytest.mark.parametrize("action", ADMIN_ACTIONS)
@pytest.mark.parametrize(
    "roles", [(), (Role.STUDENT,), (Role.TEACHER,), (Role.STUDENT, Role.TEACHER)]
)
def test_admin_actions_need_admin(action: Action, roles: tuple[Role, ...]) -> None:
    assert not can(principal(*roles), action)
    assert can(principal(*roles, Role.ADMIN), action)


@pytest.mark.parametrize("action", USER_ACTIONS)
def test_user_actions_allow_any_active_user(action: Action) -> None:
    assert can(principal(), action)
    assert can(principal(Role.STUDENT), action)


@pytest.mark.parametrize("action", SCOPED_ACTIONS)
def test_scoped_actions_need_more_than_an_account(action: Action) -> None:
    assert not can(principal(), action)
    assert not can(principal(Role.TEACHER), action)


def test_unknown_action_is_denied() -> None:
    assert not can(principal(Role.ADMIN), "admin:everything")  # type: ignore[arg-type]


# --- Course-scoped rules ---------------------------------------------------------------


def test_course_visibility_needs_role_and_relation() -> None:
    enrolled = CourseAccess(is_enrolled=True)
    teaching = CourseAccess(is_teacher=True)
    assert course_visible(principal(Role.STUDENT), enrolled)
    assert not course_visible(principal(Role.TEACHER), enrolled)  # enrollment without student role
    assert course_visible(principal(Role.TEACHER), teaching)
    assert not course_visible(principal(Role.STUDENT), teaching)  # assignment without teacher role
    assert course_visible(principal(Role.ADMIN), CourseAccess())
    assert not course_visible(principal(Role.STUDENT), CourseAccess())


def test_archived_course_hidden_from_students_only() -> None:
    assert not course_visible(
        principal(Role.STUDENT), CourseAccess(is_enrolled=True, archived=True)
    )
    assert course_visible(principal(Role.TEACHER), CourseAccess(is_teacher=True, archived=True))


def test_course_staff_and_admin_actions() -> None:
    teacher, student, admin = (
        principal(Role.TEACHER),
        principal(Role.STUDENT),
        principal(Role.ADMIN),
    )
    teaching, enrolled = CourseAccess(is_teacher=True), CourseAccess(is_enrolled=True)
    assert can(teacher, Action.LECTURE_CREATE, teaching)
    assert can(teacher, Action.COURSE_UPDATE, teaching)
    assert not can(teacher, Action.COURSE_ARCHIVE, teaching)
    assert not can(teacher, Action.COURSE_TEACHERS_MANAGE, teaching)
    assert not can(student, Action.LECTURE_CREATE, enrolled)
    assert can(student, Action.LECTURE_READ, enrolled)
    assert can(admin, Action.COURSE_TEACHERS_MANAGE, CourseAccess())
    assert not can(teacher, Action.LECTURE_CREATE, None)  # no course context, no permission
    assert can(student, Action.COURSES_JOIN)
    assert not can(teacher, Action.COURSES_JOIN)
