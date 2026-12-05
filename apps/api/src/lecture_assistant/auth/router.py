"""Auth (through Supabase Auth), profile, invitation acceptance and languages.

Auth endpoints are public and rate limited per IP: 10 requests per minute.
"""

import contextlib
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select

from lecture_assistant.analytics.service import end_session, now_utc, record_server_event
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.deps import (
    AccountDisabledError,
    CurrentClaims,
    authorize,
    bearer_token,
)
from lecture_assistant.auth.models import Invitation, Role, User, UserRole
from lecture_assistant.auth.provider import AuthFailure, AuthProvider, AuthProviderError
from lecture_assistant.auth.schemas import (
    AcceptedResponse,
    AcceptInvitationRequest,
    ForgotPasswordRequest,
    LanguageResponse,
    LanguagesResponse,
    LoginRequest,
    MeResponse,
    RefreshRequest,
    ResetPasswordRequest,
    SignUpRequest,
    TokenResponse,
    UpdateMeRequest,
)
from lecture_assistant.auth.service import RoleCache, grant_role, provision_user
from lecture_assistant.auth.tokens import TokenVerifier
from lecture_assistant.core.deps import DbSession, RateLimiterDep, SettingsDep, client_ip
from lecture_assistant.core.errors import AppError, NotFoundError, UnauthorizedError
from lecture_assistant.core.hashing import keyed_hash, token_hash
from lecture_assistant.core.models import Language
from lecture_assistant.core.ratelimit import enforce
from lecture_assistant.policy import Action, Principal

AUTH_RATE_LIMIT = 10  # per IP per minute (blueprint section 9)

router = APIRouter(prefix="/api/v1")


class InvalidCredentialsError(AppError):
    status = 401
    code = "invalid-credentials"
    title = "Email or password is incorrect"


class EmailNotConfirmedError(AppError):
    status = 403
    code = "email-not-confirmed"
    title = "Email address not verified yet"


class WeakPasswordError(AppError):
    status = 422
    code = "weak-password"
    title = "Password is too weak"


class InvalidInvitationError(NotFoundError):
    code = "invalid-invitation"
    title = "Invitation not found or expired"


def get_auth_provider(request: Request) -> AuthProvider:
    provider: AuthProvider = request.app.state.auth_provider
    return provider


AuthProviderDep = Annotated[AuthProvider, Depends(get_auth_provider)]


async def _limit(request: Request, limiter: RateLimiterDep, settings: SettingsDep) -> None:
    ip = keyed_hash(settings.hash_salt.get_secret_value(), client_ip(request))
    await enforce(limiter, f"auth:{ip}", AUTH_RATE_LIMIT)


AuthRateLimit = Depends(_limit)


async def _me(db: DbSession, principal: Principal) -> MeResponse:
    user = await db.get(User, principal.id)
    if user is None:  # pragma: no cover - principal implies a row
        raise UnauthorizedError()
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        preferred_language=user.preferred_language,
        roles=sorted(principal.roles),
        created_at=user.created_at,
    )


@router.post(
    "/auth/signup",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AuthRateLimit],
    operation_id="signUp",
    tags=["auth"],
)
async def sign_up(
    body: SignUpRequest, db: DbSession, provider: AuthProviderDep, settings: SettingsDep
) -> AcceptedResponse:
    """Register a student. Sends a verification email; access starts after verification.
    The answer is the same whether or not the email is already registered."""
    try:
        await provider.sign_up(
            body.email, body.password, body.full_name, f"{settings.app_base_url}/auth/callback"
        )
    except AuthProviderError as exc:
        if exc.failure is AuthFailure.WEAK_PASSWORD:
            raise WeakPasswordError() from exc
        if exc.failure is not AuthFailure.USER_EXISTS:
            raise
    else:
        record_server_event(db, "auth.registered", user_id=None)
        await db.commit()
    return AcceptedResponse()


@router.post("/auth/login", dependencies=[AuthRateLimit], operation_id="logIn", tags=["auth"])
async def log_in(
    request: Request,
    body: LoginRequest,
    db: DbSession,
    provider: AuthProviderDep,
    settings: SettingsDep,
) -> TokenResponse:
    try:
        session = await provider.sign_in(body.email, body.password)
    except AuthProviderError as exc:
        reason = exc.failure.value if exc.failure in _LOGIN_REASONS else "other"
        record_server_event(
            db,
            "auth.login_failed",
            user_id=None,
            properties={
                "email_hash": keyed_hash(settings.hash_salt.get_secret_value(), body.email),
                "reason": reason,
            },
        )
        await db.commit()
        if exc.failure is AuthFailure.EMAIL_NOT_CONFIRMED:
            raise EmailNotConfirmedError() from exc
        if exc.failure is AuthFailure.USER_BANNED:
            raise AccountDisabledError() from exc
        raise InvalidCredentialsError() from exc

    verifier: TokenVerifier = request.app.state.token_verifier
    claims = await verifier.verify(session.access_token)
    await provision_user(db, claims)
    await db.flush()
    user = await db.get(User, claims.user_id)
    if user is not None:
        user.last_login_at = now_utc()
    record_server_event(db, "auth.login_succeeded", user_id=claims.user_id)
    await db.commit()
    return TokenResponse(
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_in=session.expires_in,
    )


_LOGIN_REASONS = {
    AuthFailure.INVALID_CREDENTIALS,
    AuthFailure.EMAIL_NOT_CONFIRMED,
    AuthFailure.USER_BANNED,
}


@router.post(
    "/auth/refresh", dependencies=[AuthRateLimit], operation_id="refreshToken", tags=["auth"]
)
async def refresh(body: RefreshRequest, provider: AuthProviderDep) -> TokenResponse:
    try:
        session = await provider.refresh(body.refresh_token)
    except AuthProviderError as exc:
        if exc.failure is AuthFailure.USER_BANNED:
            raise AccountDisabledError() from exc
        raise UnauthorizedError("Session expired, sign in again") from exc
    return TokenResponse(
        access_token=session.access_token,
        refresh_token=session.refresh_token,
        expires_in=session.expires_in,
    )


@router.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="logOut",
    tags=["auth"],
)
async def log_out(
    claims: CurrentClaims,
    token: Annotated[str, Depends(bearer_token)],
    db: DbSession,
    provider: AuthProviderDep,
) -> Response:
    # Already signed out or session gone: logging out is idempotent.
    with contextlib.suppress(AuthProviderError):
        await provider.sign_out(token)
    if await db.get(User, claims.user_id) is not None:
        await end_session(db, claims.user_id)
        record_server_event(db, "auth.logout", user_id=claims.user_id)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/auth/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[AuthRateLimit],
    operation_id="forgotPassword",
    tags=["auth"],
)
async def forgot_password(
    body: ForgotPasswordRequest, provider: AuthProviderDep, settings: SettingsDep
) -> AcceptedResponse:
    """Send a reset link. Same answer for unknown emails, so accounts cannot be probed."""
    with contextlib.suppress(AuthProviderError):
        await provider.send_password_reset(body.email, f"{settings.app_base_url}/reset-password")
    return AcceptedResponse()


@router.post(
    "/auth/password/reset",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[AuthRateLimit],
    operation_id="resetPassword",
    tags=["auth"],
)
async def reset_password(
    body: ResetPasswordRequest,
    _claims: CurrentClaims,
    token: Annotated[str, Depends(bearer_token)],
    provider: AuthProviderDep,
) -> Response:
    """Set a new password with the recovery session from the reset email."""
    await _update_password(provider, token, body.password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _update_password(provider: AuthProvider, token: str, password: str) -> None:
    try:
        await provider.update_password(token, password)
    except AuthProviderError as exc:
        if exc.failure is AuthFailure.WEAK_PASSWORD:
            raise WeakPasswordError() from exc
        raise UnauthorizedError("Link expired, request a new one") from exc


@router.post(
    "/invitations/accept",
    dependencies=[AuthRateLimit],
    operation_id="acceptInvitation",
    tags=["auth"],
)
async def accept_invitation(
    request: Request,
    body: AcceptInvitationRequest,
    claims: CurrentClaims,
    token: Annotated[str, Depends(bearer_token)],
    db: DbSession,
    provider: AuthProviderDep,
) -> MeResponse:
    """Finish a teacher or admin invitation: set the password and receive the role."""
    invitation = await db.scalar(
        select(Invitation).where(Invitation.token_hash == token_hash(body.token)).with_for_update()
    )
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.expires_at <= now_utc()
        or invitation.email.lower() != claims.email
    ):
        raise InvalidInvitationError()

    await _update_password(provider, token, body.password)

    user = await db.get(User, claims.user_id)
    if user is None:
        await provision_user(db, claims)  # pending invitation: no student role
        await db.flush()
        user = await db.get(User, claims.user_id)
    if user is None:  # pragma: no cover
        raise UnauthorizedError()
    user.full_name = body.full_name
    await grant_role(db, user.id, Role(invitation.role), actor_id=invitation.invited_by)
    invitation.accepted_at = now_utc()
    invitation.accepted_by = user.id
    record_audit(
        db,
        actor_id=user.id,
        action="invitation.accepted",
        target_type="invitation",
        target_id=invitation.id,
        after={"role": invitation.role},
    )
    await db.commit()

    cache: RoleCache = request.app.state.role_cache
    cache.invalidate(user.id)
    roles = await db.scalars(select(UserRole.role).where(UserRole.user_id == user.id))
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        preferred_language=user.preferred_language,
        roles=sorted(Role(r) for r in roles),
        created_at=user.created_at,
    )


@router.get("/me", operation_id="getMe", tags=["me"])
async def get_me(
    db: DbSession, principal: Annotated[Principal, Depends(authorize(Action.ME_READ))]
) -> MeResponse:
    return await _me(db, principal)


class UnknownLanguageError(AppError):
    status = 422
    code = "unknown-language"
    title = "Unknown language"


@router.patch("/me", operation_id="updateMe", tags=["me"])
async def update_me(
    body: UpdateMeRequest,
    db: DbSession,
    principal: Annotated[Principal, Depends(authorize(Action.ME_UPDATE))],
) -> MeResponse:
    user = await db.get(User, principal.id)
    if user is None:  # pragma: no cover
        raise UnauthorizedError()
    if body.preferred_language is not None:
        if await db.get(Language, body.preferred_language) is None:
            raise UnknownLanguageError()
        user.preferred_language = body.preferred_language
    if body.full_name is not None:
        user.full_name = body.full_name
    await db.commit()
    return await _me(db, principal)


@router.get("/languages", operation_id="listLanguages", tags=["me"])
async def list_languages(
    db: DbSession,
    _principal: Annotated[Principal, Depends(authorize(Action.LANGUAGES_LIST))],
) -> LanguagesResponse:
    rows = await db.scalars(select(Language).order_by(func.lower(Language.name)))
    return LanguagesResponse(items=[LanguageResponse.model_validate(r) for r in rows])
