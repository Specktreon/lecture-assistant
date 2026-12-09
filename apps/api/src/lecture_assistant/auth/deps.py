"""FastAPI dependencies: bearer token, current user, and per-endpoint authorization."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lecture_assistant.analytics.service import touch_session
from lecture_assistant.auth.service import RoleCache, load_principal, provision_user
from lecture_assistant.auth.tokens import TokenClaims, TokenVerifier
from lecture_assistant.core.deps import DbSession
from lecture_assistant.core.errors import ForbiddenError, UnauthorizedError
from lecture_assistant.core.logging import user_id_var
from lecture_assistant.policy import Action, Principal, can

_bearer = HTTPBearer(auto_error=False, description="Supabase access token")


class AccountDisabledError(ForbiddenError):
    code = "account-disabled"
    title = "This account is disabled"


def bearer_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError()
    return credentials.credentials


async def get_claims(request: Request, token: Annotated[str, Depends(bearer_token)]) -> TokenClaims:
    verifier: TokenVerifier = request.app.state.token_verifier
    claims = await verifier.verify(token)
    user_id_var.set(str(claims.user_id))
    return claims


def _ua_family(user_agent: str | None) -> str | None:
    if not user_agent:
        return None
    for family in ("Edg", "Firefox", "Chrome", "Safari"):
        if family in user_agent:
            return "Edge" if family == "Edg" else family
    return "Other"


async def get_principal(
    request: Request, db: DbSession, claims: Annotated[TokenClaims, Depends(get_claims)]
) -> Principal:
    """The signed-in user with roles from the database. Creates the profile on first use
    and keeps the app session alive."""
    cache: RoleCache = request.app.state.role_cache
    principal = cache.get(claims.user_id)
    if principal is None:
        principal = await load_principal(db, claims.user_id)
        if principal is None:
            await provision_user(db, claims)
            await db.flush()
            principal = await load_principal(db, claims.user_id)
        if principal is None:  # an erased account's leftover token
            raise UnauthorizedError()
        cache.put(principal)
    if not principal.is_active:
        await db.rollback()
        raise AccountDisabledError()
    request.state.session_id = await touch_session(
        db, principal.id, ua_family=_ua_family(request.headers.get("user-agent"))
    )
    await db.commit()
    return principal


def authorize(action: Action) -> Callable[..., Coroutine[Any, Any, Principal]]:
    """Dependency for an endpoint that performs `action`. Records the action on the route
    function so the authorization-matrix test can check every endpoint declares one."""

    async def dependency(
        principal: Annotated[Principal, Depends(get_principal)],
    ) -> Principal:
        if not can(principal, action):
            raise ForbiddenError()
        return principal

    dependency.policy_action = action  # type: ignore[attr-defined]
    return dependency


CurrentClaims = Annotated[TokenClaims, Depends(get_claims)]
