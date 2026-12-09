"""In-memory stand-ins for Supabase Auth: an ES256 key pair, a JWKS loader and a fake
GoTrue that issues real signed tokens, so the production verifier runs unchanged."""

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from lecture_assistant.auth.provider import AuthFailure, AuthProviderError, AuthSession
from lecture_assistant.auth.tokens import TokenVerifier

ISSUER = "http://supabase.test/auth/v1"
AUDIENCE = "authenticated"


class KeyPair:
    def __init__(self, kid: str = "test-key") -> None:
        self.kid = kid
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        public_jwk: dict[str, Any] = jwt.algorithms.ECAlgorithm.to_jwk(
            self.private_key.public_key(), as_dict=True
        )
        self.jwk = {**public_jwk, "kid": kid, "alg": "ES256", "use": "sig"}

    def sign(self, claims: dict[str, Any], *, alg: str = "ES256") -> str:
        return jwt.encode(claims, self.private_key, algorithm=alg, headers={"kid": self.kid})


def make_claims(
    user_id: uuid.UUID,
    email: str,
    *,
    full_name: str = "",
    expires_in: int = 3600,
    method: str = "password",
    **overrides: Any,
) -> dict[str, Any]:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": str(user_id),
        "email": email,
        "role": "authenticated",
        "iat": now,
        "exp": now + expires_in,
        "session_id": str(uuid.uuid4()),
        "is_anonymous": False,
        "amr": [{"method": method, "timestamp": now}],
        "user_metadata": {"full_name": full_name} if full_name else {},
        "app_metadata": {"provider": "email"},
    }
    claims.update(overrides)
    return claims


class StaticJwks:
    def __init__(self, *keys: KeyPair) -> None:
        self.keys = list(keys)
        self.loads = 0

    async def __call__(self) -> dict[str, Any]:
        self.loads += 1
        return {"keys": [k.jwk for k in self.keys]}


def make_verifier(jwks: StaticJwks) -> TokenVerifier:
    return TokenVerifier(jwks, issuer=ISSUER, audience=AUDIENCE)


@dataclass
class FakeUser:
    id: uuid.UUID
    email: str
    password: str | None
    full_name: str = ""
    confirmed: bool = False
    banned: bool = False
    invited: bool = False


@dataclass
class FakeAuthProvider:
    """Behaves like GoTrue for the calls the API makes. Emails are recorded, not sent."""

    keys: KeyPair
    users: dict[str, FakeUser] = field(default_factory=dict)
    sent: list[tuple[str, str, str]] = field(default_factory=list)  # (kind, email, link)
    refresh_tokens: dict[str, str] = field(default_factory=dict)  # token -> email
    revoked: set[str] = field(default_factory=set)

    def token_for(self, email: str, *, method: str = "password", **overrides: Any) -> str:
        user = self.users[email]
        return self.keys.sign(
            make_claims(user.id, user.email, full_name=user.full_name, method=method, **overrides)
        )

    def add_user(
        self, email: str, password: str, *, confirmed: bool = True, full_name: str = ""
    ) -> FakeUser:
        user = FakeUser(uuid.uuid4(), email, password, full_name, confirmed=confirmed)
        self.users[email] = user
        return user

    def _session(self, user: FakeUser) -> AuthSession:
        refresh = uuid.uuid4().hex
        self.refresh_tokens[refresh] = user.email
        return AuthSession(self.token_for(user.email), refresh, 3600, user.id)

    async def sign_up(self, email: str, password: str, full_name: str, redirect_to: str) -> None:
        if len(password) < 10 or password.isalpha():
            raise AuthProviderError(AuthFailure.WEAK_PASSWORD)
        if email in self.users:
            return  # GoTrue answers with fake data for existing emails
        self.add_user(email, password, confirmed=False, full_name=full_name)
        self.sent.append(("confirm", email, redirect_to))

    async def sign_in(self, email: str, password: str) -> AuthSession:
        user = self.users.get(email)
        if user is None or user.password != password:
            raise AuthProviderError(AuthFailure.INVALID_CREDENTIALS)
        if user.banned:
            raise AuthProviderError(AuthFailure.USER_BANNED)
        if not user.confirmed:
            raise AuthProviderError(AuthFailure.EMAIL_NOT_CONFIRMED)
        return self._session(user)

    async def refresh(self, refresh_token: str) -> AuthSession:
        email = self.refresh_tokens.pop(refresh_token, None)
        if email is None:
            raise AuthProviderError(AuthFailure.INVALID_TOKEN)
        user = self.users[email]
        if user.banned:
            raise AuthProviderError(AuthFailure.USER_BANNED)
        return self._session(user)

    async def sign_out(self, access_token: str) -> None:
        self.revoked.add(access_token)

    async def send_password_reset(self, email: str, redirect_to: str) -> None:
        if email in self.users:
            self.sent.append(("recovery", email, redirect_to))

    async def update_password(self, access_token: str, password: str) -> None:
        if len(password) < 10 or password.isalpha():
            raise AuthProviderError(AuthFailure.WEAK_PASSWORD)
        claims = jwt.decode(access_token, options={"verify_signature": False})
        user = self.users[claims["email"]]
        user.password = password
        user.confirmed = True

    async def invite(self, email: str, redirect_to: str) -> uuid.UUID:
        existing = self.users.get(email)
        if existing is not None and existing.confirmed:
            raise AuthProviderError(AuthFailure.USER_EXISTS)
        user = existing or FakeUser(uuid.uuid4(), email, None, invited=True)
        self.users[email] = user
        self.sent.append(("invite", email, redirect_to))
        return user.id

    async def delete_user(self, user_id: uuid.UUID) -> None:
        for email, user in list(self.users.items()):
            if user.id == user_id:
                del self.users[email]

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None:
        for user in self.users.values():
            if user.id == user_id:
                user.banned = banned
                return
        raise AuthProviderError(AuthFailure.OTHER)

    async def create_confirmed_user(self, email: str, password: str) -> uuid.UUID:
        if email in self.users:
            raise AuthProviderError(AuthFailure.USER_EXISTS)
        return self.add_user(email, password).id
