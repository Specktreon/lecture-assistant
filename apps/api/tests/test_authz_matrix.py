"""Generated authorization matrix: every endpoint x every kind of user.

`ACCESS` is the single human-written expectation. The test fails when an endpoint is
missing from it, so new endpoints cannot ship without a decision. Course membership
(enrolled student, assigned teacher) joins the principal list in Phase 2.
"""

import json
import uuid
from enum import StrEnum
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from lecture_assistant.auth.models import Role, UserStatus
from lecture_assistant.core.ratelimit import MemoryRateLimiter
from lecture_assistant.policy import Action
from tests.conftest import MakeUser


class Access(StrEnum):
    PUBLIC = "public"  # no token
    TOKEN = "token"  # any valid token, even a disabled account (logout, reset, accept)
    USER = "user"  # any active user
    ADMIN = "admin"  # active user with the admin role


ACCESS: dict[tuple[str, str], Access] = {
    ("GET", "/healthz"): Access.PUBLIC,
    ("POST", "/api/v1/auth/signup"): Access.PUBLIC,
    ("POST", "/api/v1/auth/login"): Access.PUBLIC,
    ("POST", "/api/v1/auth/refresh"): Access.PUBLIC,
    ("POST", "/api/v1/auth/password/forgot"): Access.PUBLIC,
    ("POST", "/api/v1/auth/password/reset"): Access.TOKEN,
    ("POST", "/api/v1/auth/logout"): Access.TOKEN,
    ("POST", "/api/v1/invitations/accept"): Access.TOKEN,
    ("GET", "/api/v1/me"): Access.USER,
    ("PATCH", "/api/v1/me"): Access.USER,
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
}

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


def expected_allowed(access: Access, principal: str) -> bool:
    spec = PRINCIPALS[principal]
    if access is Access.PUBLIC:
        return True
    if spec is None:
        return False
    roles, status = spec
    if access is Access.TOKEN:
        return True
    if status is not UserStatus.ACTIVE:
        return False
    return access is Access.USER or Role.ADMIN in roles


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
            assert actions.pop().value.startswith("admin:") == (access is Access.ADMIN), key


def _url(path: str) -> str:
    return path.replace("{user_id}", str(uuid.uuid4())).replace("{role}", "teacher")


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
        allowed = expected_allowed(access, principal)
        if allowed:
            ok = response.status_code not in (401, 403) and response.status_code < 500
        elif spec is None:
            ok = response.status_code == 401
        else:
            ok = response.status_code == 403
        if not ok:
            failures.append((method, path, access.value, response.status_code))
    assert failures == []
