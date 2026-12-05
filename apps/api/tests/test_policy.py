import uuid

import pytest

from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.policy import RULES, Action, Principal, can


def principal(*roles: Role, status: UserStatus = UserStatus.ACTIVE) -> Principal:
    return Principal(id=uuid.uuid4(), email="u@example.org", roles=frozenset(roles), status=status)


ADMIN_ACTIONS = [a for a in Action if a.value.startswith("admin:")]
USER_ACTIONS = [a for a in Action if not a.value.startswith("admin:")]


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


def test_unknown_action_is_denied() -> None:
    assert not can(principal(Role.ADMIN), "admin:everything")  # type: ignore[arg-type]
