"""Access-token verification against the Supabase Auth JWKS.

Only asymmetric algorithms are accepted, so a leaked API key cannot mint tokens. Roles are
never read from the token: `policy` loads them from `user_roles`.
"""

import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from lecture_assistant.core.errors import UnauthorizedError, UpstreamUnavailableError

ALGORITHMS = ["ES256", "RS256", "EdDSA"]
JWKS_CACHE_SECONDS = 600

JwksLoader = Callable[[], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    email: str
    full_name: str
    session_id: str | None
    auth_methods: tuple[str, ...]
    # Verified JWT expiry, used to end long-lived streams without waiting for a request.
    expires_at: float | None = None


def http_jwks_loader(url: str, client: httpx.AsyncClient) -> JwksLoader:
    async def load() -> dict[str, Any]:
        try:
            response = await client.get(url, timeout=5.0)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise UpstreamUnavailableError("Authentication service unavailable") from exc
        data: dict[str, Any] = response.json()
        return data

    return load


class TokenVerifier:
    def __init__(self, load_jwks: JwksLoader, *, issuer: str, audience: str) -> None:
        self._load_jwks = load_jwks
        self._issuer = issuer
        self._audience = audience
        self._keys: dict[str, jwt.PyJWK] = {}
        self._loaded_at = 0.0

    async def _key(self, kid: str) -> jwt.PyJWK:
        stale = time.monotonic() - self._loaded_at > JWKS_CACHE_SECONDS
        if stale or kid not in self._keys:
            # Unknown kid may mean a key rotation: refetch, at most once per call.
            jwks = await self._load_jwks()
            self._keys = {
                key["kid"]: jwt.PyJWK(key)
                for key in jwks.get("keys", [])
                if "kid" in key and key.get("alg") in ALGORITHMS
            }
            self._loaded_at = time.monotonic()
        key = self._keys.get(kid)
        if key is None:
            raise UnauthorizedError("Invalid access token")
        return key

    async def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise UnauthorizedError("Invalid access token") from exc
        if header.get("alg") not in ALGORITHMS or not isinstance(header.get("kid"), str):
            raise UnauthorizedError("Invalid access token")
        key = await self._key(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                options={"require": ["exp", "sub", "aud", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise UnauthorizedError("Access token expired") from exc
        except jwt.PyJWTError as exc:
            raise UnauthorizedError("Invalid access token") from exc
        return _to_claims(claims)


def _to_claims(claims: dict[str, Any]) -> TokenClaims:
    try:
        user_id = uuid.UUID(str(claims["sub"]))
    except ValueError as exc:
        raise UnauthorizedError("Invalid access token") from exc
    email = claims.get("email")
    if not isinstance(email, str) or not email or claims.get("is_anonymous") is True:
        raise UnauthorizedError("Invalid access token")
    metadata = claims.get("user_metadata")
    full_name = metadata.get("full_name") if isinstance(metadata, dict) else None
    amr = claims.get("amr")
    methods = (
        tuple(
            str(entry.get("method"))
            for entry in amr
            if isinstance(entry, dict) and "method" in entry
        )
        if isinstance(amr, list)
        else ()
    )
    session_id = claims.get("session_id")
    return TokenClaims(
        user_id=user_id,
        email=email.strip().lower(),
        full_name=full_name.strip() if isinstance(full_name, str) else "",
        session_id=session_id if isinstance(session_id, str) else None,
        auth_methods=methods,
        expires_at=float(claims["exp"]) if "exp" in claims else None,
    )
