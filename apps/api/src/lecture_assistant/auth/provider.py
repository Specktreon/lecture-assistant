"""Supabase Auth (GoTrue) behind a small interface. Tests use an in-memory fake.

The browser never calls Supabase: the API does, so failed logins are visible server-side
and auth endpoints are rate limited per IP (ADR 0011).
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from lecture_assistant.core.errors import UpstreamUnavailableError

BAN_FOREVER = "876000h"  # about 100 years; GoTrue has no permanent ban value


class AuthFailure(StrEnum):
    INVALID_CREDENTIALS = "invalid_credentials"
    EMAIL_NOT_CONFIRMED = "email_not_confirmed"
    USER_BANNED = "user_banned"
    WEAK_PASSWORD = "weak_password"  # noqa: S105 - error code
    USER_EXISTS = "user_exists"
    INVALID_TOKEN = "invalid_token"  # noqa: S105 - error code
    NOT_FOUND = "user_not_found"
    OTHER = "other"


class AuthProviderError(Exception):
    def __init__(self, failure: AuthFailure) -> None:
        super().__init__(failure.value)
        self.failure = failure


@dataclass(frozen=True)
class AuthSession:
    access_token: str
    refresh_token: str
    expires_in: int
    user_id: uuid.UUID


class AuthProvider(Protocol):
    async def sign_up(self, email: str, password: str, full_name: str, redirect_to: str) -> None:
        """Create an unconfirmed user and send the verification email."""
        ...

    async def sign_in(self, email: str, password: str) -> AuthSession: ...

    async def refresh(self, refresh_token: str) -> AuthSession: ...

    async def sign_out(self, access_token: str) -> None: ...

    async def send_password_reset(self, email: str, redirect_to: str) -> None: ...

    async def update_password(self, access_token: str, password: str) -> None: ...

    async def invite(self, email: str, redirect_to: str) -> uuid.UUID:
        """Create the user and send the invitation email. Returns the auth user id."""
        ...

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None: ...

    async def create_confirmed_user(self, email: str, password: str) -> uuid.UUID:
        """Admin-create a user with a verified email (first admin, E2E setup)."""
        ...

    async def delete_user(self, user_id: uuid.UUID) -> None:
        """Delete the auth account (GDPR erasure). No error if it is already gone."""
        ...


_ERROR_CODES = {
    "invalid_credentials": AuthFailure.INVALID_CREDENTIALS,
    "invalid_grant": AuthFailure.INVALID_CREDENTIALS,
    "email_not_confirmed": AuthFailure.EMAIL_NOT_CONFIRMED,
    "user_banned": AuthFailure.USER_BANNED,
    "weak_password": AuthFailure.WEAK_PASSWORD,
    "user_already_exists": AuthFailure.USER_EXISTS,
    "email_exists": AuthFailure.USER_EXISTS,
    "refresh_token_not_found": AuthFailure.INVALID_TOKEN,
    "refresh_token_already_used": AuthFailure.INVALID_TOKEN,
    "session_not_found": AuthFailure.INVALID_TOKEN,
    "bad_jwt": AuthFailure.INVALID_TOKEN,
    "user_not_found": AuthFailure.NOT_FOUND,
}


def _failure(response: httpx.Response) -> AuthProviderError:
    try:
        body: Any = response.json()
    except ValueError:
        body = {}
    code = ""
    if isinstance(body, dict):
        code = str(body.get("error_code") or body.get("error") or "")
    failure = _ERROR_CODES.get(code)
    if failure is None:
        failure = {401: AuthFailure.INVALID_TOKEN, 404: AuthFailure.NOT_FOUND}.get(
            response.status_code, AuthFailure.OTHER
        )
    return AuthProviderError(failure)


class GoTrueAuthProvider:
    def __init__(
        self, base_url: str, anon_key: str, service_role_key: str, client: httpx.AsyncClient
    ) -> None:
        self._url = f"{base_url}/auth/v1"
        self._anon_key = anon_key
        self._service_key = service_role_key
        self._client = client

    async def _request(
        self,
        method: str,
        path: str,
        *,
        bearer: str | None = None,
        admin: bool = False,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        key = self._service_key if admin else self._anon_key
        headers = {"apikey": key}
        if admin:
            headers["Authorization"] = f"Bearer {self._service_key}"
        elif bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        try:
            response = await self._client.request(
                method,
                f"{self._url}{path}",
                headers=headers,
                json=json,
                params=params,
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise UpstreamUnavailableError("Authentication service unavailable") from exc
        if response.status_code >= 500:
            raise UpstreamUnavailableError("Authentication service unavailable")
        if response.status_code >= 400:
            raise _failure(response)
        if not response.content:
            return {}
        data: Any = response.json()
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _session(data: dict[str, Any]) -> AuthSession:
        try:
            return AuthSession(
                access_token=str(data["access_token"]),
                refresh_token=str(data["refresh_token"]),
                expires_in=int(data["expires_in"]),
                user_id=uuid.UUID(str(data["user"]["id"])),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise AuthProviderError(AuthFailure.OTHER) from exc

    async def sign_up(self, email: str, password: str, full_name: str, redirect_to: str) -> None:
        await self._request(
            "POST",
            "/signup",
            params={"redirect_to": redirect_to},
            json={"email": email, "password": password, "data": {"full_name": full_name}},
        )

    async def sign_in(self, email: str, password: str) -> AuthSession:
        data = await self._request(
            "POST",
            "/token",
            params={"grant_type": "password"},
            json={"email": email, "password": password},
        )
        return self._session(data)

    async def refresh(self, refresh_token: str) -> AuthSession:
        data = await self._request(
            "POST",
            "/token",
            params={"grant_type": "refresh_token"},
            json={"refresh_token": refresh_token},
        )
        return self._session(data)

    async def sign_out(self, access_token: str) -> None:
        await self._request("POST", "/logout", bearer=access_token, params={"scope": "local"})

    async def send_password_reset(self, email: str, redirect_to: str) -> None:
        await self._request(
            "POST", "/recover", params={"redirect_to": redirect_to}, json={"email": email}
        )

    async def update_password(self, access_token: str, password: str) -> None:
        await self._request("PUT", "/user", bearer=access_token, json={"password": password})

    async def invite(self, email: str, redirect_to: str) -> uuid.UUID:
        data = await self._request(
            "POST",
            "/invite",
            admin=True,
            params={"redirect_to": redirect_to},
            json={"email": email},
        )
        try:
            return uuid.UUID(str(data["id"]))
        except (KeyError, ValueError) as exc:
            raise AuthProviderError(AuthFailure.OTHER) from exc

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None:
        await self._request(
            "PUT",
            f"/admin/users/{quote(str(user_id))}",
            admin=True,
            json={"ban_duration": BAN_FOREVER if banned else "none"},
        )

    async def delete_user(self, user_id: uuid.UUID) -> None:
        try:
            await self._request("DELETE", f"/admin/users/{quote(str(user_id))}", admin=True)
        except AuthProviderError as exc:
            if exc.failure is not AuthFailure.NOT_FOUND:
                raise

    async def create_confirmed_user(self, email: str, password: str) -> uuid.UUID:
        data = await self._request(
            "POST",
            "/admin/users",
            admin=True,
            json={"email": email, "password": password, "email_confirm": True},
        )
        try:
            return uuid.UUID(str(data["id"]))
        except (KeyError, ValueError) as exc:
            raise AuthProviderError(AuthFailure.OTHER) from exc
