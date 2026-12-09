"""Authorization: the only place that decides who may do what.

Deny by default. Every endpoint declares one `Action`; `can(user, action, resource)`
answers it from the user's roles (loaded from `user_roles`, never from the token) and,
from Phase 2, course memberships. Course-scoped denials surface as 404 in the routers.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from lecture_assistant.auth.models import Role, UserStatus


class Action(StrEnum):
    ME_READ = "me:read"
    ME_UPDATE = "me:update"
    ME_ACTIVITY_READ = "me:activity:read"
    ME_EXPORT = "me:export"
    ME_DELETE = "me:delete"
    LANGUAGES_LIST = "languages:list"
    EVENTS_CREATE = "events:create"
    ADMIN_USERS_LIST = "admin:users:list"
    ADMIN_USERS_UPDATE = "admin:users:update"
    ADMIN_ROLES_GRANT = "admin:roles:grant"
    ADMIN_ROLES_REVOKE = "admin:roles:revoke"
    ADMIN_INVITATIONS_LIST = "admin:invitations:list"
    ADMIN_INVITATIONS_CREATE = "admin:invitations:create"
    ADMIN_AUDIT_READ = "admin:audit:read"
    ADMIN_ANALYTICS_READ = "admin:analytics:read"
    ADMIN_SETTINGS_READ = "admin:settings:read"
    ADMIN_SETTINGS_UPDATE = "admin:settings:update"
    # Courses and lectures (Milestone D). Course-scoped actions take a `CourseAccess`.
    COURSES_LIST = "courses:list"
    COURSES_CREATE = "admin:courses:create"
    COURSES_JOIN = "courses:join"
    COURSE_READ = "course:read"
    COURSE_UPDATE = "course:update"
    COURSE_ARCHIVE = "admin:course:archive"
    COURSE_JOIN_CODE_MANAGE = "course:join-code:manage"
    COURSE_ROSTER_READ = "course:roster:read"
    COURSE_STUDENT_REMOVE = "course:student:remove"
    COURSE_TEACHERS_MANAGE = "admin:course:teachers"
    COURSE_ANALYTICS_READ = "course:analytics:read"
    LECTURES_LIST = "course:lectures:list"
    LECTURE_CREATE = "course:lecture:create"
    LECTURE_READ = "lecture:read"
    LECTURE_UPDATE = "lecture:update"
    LECTURE_ARCHIVE = "lecture:archive"
    LECTURE_RESOLVE_LINK = "lectures:resolve-link"
    # Recording and live transcription (Milestone E). Take a `CourseAccess`.
    LECTURE_RECORD = "lecture:record"
    RECORDING_CONTROL = "recording:control"
    LIVE_STATE_READ = "lecture:live:read"
    # Final transcript review and publication (Milestone G). Take a `CourseAccess`.
    TRANSCRIPT_READ = "lecture:transcript:read"
    TRANSCRIPT_EDIT = "lecture:transcript:edit"
    TRANSCRIPT_PUBLISH = "lecture:transcript:publish"
    RECORDING_AUDIO_DELETE = "lecture:audio:delete"
    # Study materials (Milestone I). Take a `CourseAccess`.
    MATERIALS_READ = "lecture:materials:read"
    MATERIALS_EDIT = "lecture:materials:edit"
    MATERIALS_PUBLISH = "lecture:materials:publish"
    FLASHCARDS_STUDY = "lecture:flashcards:study"
    # Uploaded recordings use LECTURE_RECORD; slides (Milestone L). Take a `CourseAccess`.
    SLIDES_MANAGE = "lecture:slides:manage"
    SLIDES_READ = "lecture:slides:read"


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    email: str
    roles: frozenset[Role] = field(default_factory=frozenset)
    status: UserStatus = UserStatus.ACTIVE

    @property
    def is_active(self) -> bool:
        return self.status is UserStatus.ACTIVE

    def has(self, role: Role) -> bool:
        return role in self.roles


@dataclass(frozen=True)
class CourseAccess:
    """A user's relation to one course, loaded by the router before asking `can`.

    Assignments and enrollments only count while the user still holds the matching role,
    so revoking a role takes effect everywhere at once.
    """

    is_teacher: bool = False
    is_enrolled: bool = False
    archived: bool = False


Rule = Callable[[Principal, object | None], bool]


def _any_user(_user: Principal, _resource: object | None) -> bool:
    return True


def _admin(user: Principal, _resource: object | None) -> bool:
    return user.has(Role.ADMIN)


def _student(user: Principal, _resource: object | None) -> bool:
    return user.has(Role.STUDENT)


def _course(resource: object | None) -> CourseAccess:
    if not isinstance(resource, CourseAccess):
        return CourseAccess()  # no course context: no course permissions
    return resource


def _teaches(user: Principal, resource: object | None) -> bool:
    return user.has(Role.TEACHER) and _course(resource).is_teacher


def course_visible(user: Principal, resource: object | None) -> bool:
    """Can the user know this course exists? Everyone else gets 404, not 403."""
    access = _course(resource)
    if user.has(Role.ADMIN) or _teaches(user, access):
        return True
    return user.has(Role.STUDENT) and access.is_enrolled and not access.archived


def _course_staff(user: Principal, resource: object | None) -> bool:
    return user.has(Role.ADMIN) or _teaches(user, resource)


def _course_admin(user: Principal, _resource: object | None) -> bool:
    return user.has(Role.ADMIN)


RULES: dict[Action, Rule] = {
    Action.ME_READ: _any_user,
    Action.ME_UPDATE: _any_user,
    Action.ME_ACTIVITY_READ: _any_user,
    Action.ME_EXPORT: _any_user,
    Action.ME_DELETE: _any_user,
    Action.LANGUAGES_LIST: _any_user,
    Action.EVENTS_CREATE: _any_user,
    Action.ADMIN_USERS_LIST: _admin,
    Action.ADMIN_USERS_UPDATE: _admin,
    Action.ADMIN_ROLES_GRANT: _admin,
    Action.ADMIN_ROLES_REVOKE: _admin,
    Action.ADMIN_INVITATIONS_LIST: _admin,
    Action.ADMIN_INVITATIONS_CREATE: _admin,
    Action.ADMIN_AUDIT_READ: _admin,
    Action.ADMIN_ANALYTICS_READ: _admin,
    Action.ADMIN_SETTINGS_READ: _admin,
    Action.ADMIN_SETTINGS_UPDATE: _admin,
    Action.COURSES_LIST: _any_user,
    Action.COURSES_CREATE: _admin,
    Action.COURSES_JOIN: _student,
    Action.COURSE_READ: course_visible,
    Action.COURSE_UPDATE: _course_staff,
    Action.COURSE_ARCHIVE: _course_admin,
    Action.COURSE_JOIN_CODE_MANAGE: _course_staff,
    Action.COURSE_ROSTER_READ: _course_staff,
    Action.COURSE_STUDENT_REMOVE: _course_staff,
    Action.COURSE_TEACHERS_MANAGE: _course_admin,
    Action.COURSE_ANALYTICS_READ: _course_staff,
    Action.LECTURES_LIST: course_visible,
    Action.LECTURE_CREATE: _course_staff,
    Action.LECTURE_READ: course_visible,
    Action.LECTURE_UPDATE: _course_staff,
    Action.LECTURE_ARCHIVE: _course_staff,
    Action.LECTURE_RESOLVE_LINK: _any_user,
    Action.LECTURE_RECORD: _course_staff,
    Action.RECORDING_CONTROL: _course_staff,
    Action.LIVE_STATE_READ: course_visible,
    # Students may ask; the router answers 404 until the transcript is published.
    Action.TRANSCRIPT_READ: course_visible,
    Action.TRANSCRIPT_EDIT: _course_staff,
    Action.TRANSCRIPT_PUBLISH: _course_staff,
    Action.RECORDING_AUDIO_DELETE: _course_staff,
    # Students may ask; the router answers 404 until the materials are published.
    Action.MATERIALS_READ: course_visible,
    Action.MATERIALS_EDIT: _course_staff,
    Action.MATERIALS_PUBLISH: _course_staff,
    Action.FLASHCARDS_STUDY: course_visible,
    Action.SLIDES_MANAGE: _course_staff,
    # Students may ask; the router answers 404 until the materials are published.
    Action.SLIDES_READ: course_visible,
}


def can(user: Principal | None, action: Action, resource: object | None = None) -> bool:
    """True only if an active user is explicitly allowed. Unknown actions are denied."""
    if user is None or not user.is_active:
        return False
    rule = RULES.get(action)
    return rule is not None and rule(user, resource)
