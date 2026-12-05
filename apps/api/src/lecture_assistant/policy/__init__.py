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
    LANGUAGES_LIST = "languages:list"
    EVENTS_CREATE = "events:create"
    ADMIN_USERS_LIST = "admin:users:list"
    ADMIN_USERS_UPDATE = "admin:users:update"
    ADMIN_ROLES_GRANT = "admin:roles:grant"
    ADMIN_ROLES_REVOKE = "admin:roles:revoke"
    ADMIN_INVITATIONS_LIST = "admin:invitations:list"
    ADMIN_INVITATIONS_CREATE = "admin:invitations:create"
    ADMIN_AUDIT_READ = "admin:audit:read"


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


Rule = Callable[[Principal, object | None], bool]


def _any_user(_user: Principal, _resource: object | None) -> bool:
    return True


def _admin(user: Principal, _resource: object | None) -> bool:
    return user.has(Role.ADMIN)


RULES: dict[Action, Rule] = {
    Action.ME_READ: _any_user,
    Action.ME_UPDATE: _any_user,
    Action.LANGUAGES_LIST: _any_user,
    Action.EVENTS_CREATE: _any_user,
    Action.ADMIN_USERS_LIST: _admin,
    Action.ADMIN_USERS_UPDATE: _admin,
    Action.ADMIN_ROLES_GRANT: _admin,
    Action.ADMIN_ROLES_REVOKE: _admin,
    Action.ADMIN_INVITATIONS_LIST: _admin,
    Action.ADMIN_INVITATIONS_CREATE: _admin,
    Action.ADMIN_AUDIT_READ: _admin,
}


def can(user: Principal | None, action: Action, resource: object | None = None) -> bool:
    """True only if an active user is explicitly allowed. Unknown actions are denied."""
    if user is None or not user.is_active:
        return False
    rule = RULES.get(action)
    return rule is not None and rule(user, resource)
