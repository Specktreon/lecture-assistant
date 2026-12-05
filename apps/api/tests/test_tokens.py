import time
import uuid

import pytest

from lecture_assistant.core.errors import UnauthorizedError
from tests.fakes import KeyPair, StaticJwks, make_claims, make_verifier

USER = uuid.uuid4()


async def test_valid_token_yields_claims() -> None:
    keys = KeyPair()
    token = keys.sign(make_claims(USER, "Ada@Example.org", full_name=" Ada "))

    claims = await make_verifier(StaticJwks(keys)).verify(token)

    assert claims.user_id == USER
    assert claims.email == "ada@example.org"
    assert claims.full_name == "Ada"
    assert claims.auth_methods == ("password",)


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 10},
        {"aud": "anon"},
        {"iss": "http://evil.test/auth/v1"},
        {"sub": "not-a-uuid"},
        {"email": ""},
        {"is_anonymous": True},
    ],
)
async def test_rejects_bad_claims(overrides: dict[str, object]) -> None:
    keys = KeyPair()
    token = keys.sign({**make_claims(USER, "a@example.org"), **overrides})

    with pytest.raises(UnauthorizedError):
        await make_verifier(StaticJwks(keys)).verify(token)


async def test_rejects_token_signed_by_unknown_key() -> None:
    trusted, attacker = KeyPair("trusted"), KeyPair("attacker")
    token = attacker.sign(make_claims(USER, "a@example.org"))

    with pytest.raises(UnauthorizedError):
        await make_verifier(StaticJwks(trusted)).verify(token)


async def test_rejects_forged_kid() -> None:
    trusted = KeyPair("same-kid")
    attacker = KeyPair("same-kid")
    token = attacker.sign(make_claims(USER, "a@example.org"))

    with pytest.raises(UnauthorizedError):
        await make_verifier(StaticJwks(trusted)).verify(token)


async def test_rejects_symmetric_tokens() -> None:
    import jwt  # noqa: PLC0415

    token = jwt.encode(
        make_claims(USER, "a@example.org"),
        "shared-secret-that-is-long-enough-for-hs256",
        algorithm="HS256",
        headers={"kid": "test-key"},
    )

    with pytest.raises(UnauthorizedError):
        await make_verifier(StaticJwks(KeyPair())).verify(token)


@pytest.mark.parametrize("token", ["", "abc", "a.b.c"])
async def test_rejects_garbage(token: str) -> None:
    with pytest.raises(UnauthorizedError):
        await make_verifier(StaticJwks(KeyPair())).verify(token)


async def test_caches_keys_and_refetches_on_rotation() -> None:
    old, new = KeyPair("old"), KeyPair("new")
    jwks = StaticJwks(old)
    verifier = make_verifier(jwks)

    await verifier.verify(old.sign(make_claims(USER, "a@example.org")))
    await verifier.verify(old.sign(make_claims(USER, "a@example.org")))
    assert jwks.loads == 1

    jwks.keys.append(new)
    await verifier.verify(new.sign(make_claims(USER, "a@example.org")))
    assert jwks.loads == 2
