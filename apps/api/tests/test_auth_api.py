import uuid

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.models import Role, User, UserRole, UserStatus
from lecture_assistant.core.hashing import keyed_hash
from tests.conftest import AppUser, MakeUser
from tests.fakes import FakeAuthProvider
from tests.helpers import audit, events

SIGNUP = {"full_name": "Ada Lovelace", "email": "Ada@Example.org", "password": "analytical 1"}


async def roles_of(db: AsyncSession, user_id: uuid.UUID) -> set[str]:
    return set(await db.scalars(select(UserRole.role).where(UserRole.user_id == user_id)))


async def test_signup_sends_verification_and_creates_no_profile_yet(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    response = await client.post("/api/v1/auth/signup", json=SIGNUP)

    assert response.status_code == 202
    assert auth.users["ada@example.org"].confirmed is False
    assert auth.sent == [("confirm", "ada@example.org", "http://localhost:3000/auth/callback")]
    assert await db.scalar(select(User.id)) is None
    assert len(await events(db, "auth.registered")) == 1


async def test_signup_answer_does_not_reveal_existing_accounts(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "whatever 1")

    response = await client.post("/api/v1/auth/signup", json=SIGNUP)

    assert response.status_code == 202


async def test_signup_rejects_weak_password(client: httpx.AsyncClient, db: AsyncSession) -> None:
    response = await client.post("/api/v1/auth/signup", json={**SIGNUP, "password": "abcdefghij"})

    assert response.status_code == 422
    assert response.json()["type"].endswith("weak-password")


async def test_signup_validates_input_without_echoing_it(
    client: httpx.AsyncClient, db: AsyncSession
) -> None:
    response = await client.post(
        "/api/v1/auth/signup", json={**SIGNUP, "email": "not-an-email", "password": "pw-1"}
    )

    assert response.status_code == 422
    assert "not-an-email" not in response.text
    assert "pw-1" not in response.text


async def test_unverified_user_cannot_log_in(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    await client.post("/api/v1/auth/signup", json=SIGNUP)

    response = await client.post(
        "/api/v1/auth/login", json={"email": SIGNUP["email"], "password": SIGNUP["password"]}
    )

    assert response.status_code == 403
    assert response.json()["type"].endswith("email-not-confirmed")
    [failed] = await events(db, "auth.login_failed")
    assert failed.user_id is None
    assert failed.properties == {
        "email_hash": keyed_hash("test-salt-0123456789", "ada@example.org"),
        "reason": "email_not_confirmed",
    }
    assert "ada" not in str(failed.properties)


async def test_first_verified_login_creates_student_profile(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    await client.post("/api/v1/auth/signup", json=SIGNUP)
    auth.users["ada@example.org"].confirmed = True  # user clicked the email link

    login = await client.post(
        "/api/v1/auth/login", json={"email": "ada@example.org", "password": SIGNUP["password"]}
    )

    assert login.status_code == 200
    tokens = login.json()
    assert tokens["token_type"] == "bearer"
    me = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.status_code == 200
    body = me.json()
    assert body["email"] == "ada@example.org"
    assert body["full_name"] == "Ada Lovelace"
    assert body["roles"] == ["student"]
    assert body["preferred_language"] == "en"
    user = await db.get(User, uuid.UUID(body["id"]))
    assert user is not None
    assert user.last_login_at is not None
    names = [e.event_name for e in await events(db)]
    assert names.count("auth.email_verified") == 1
    assert names.count("auth.login_succeeded") == 1
    assert names.count("session.started") == 1
    assert [a.action for a in await audit(db)] == ["user.created", "role.granted"]


async def test_wrong_password_is_rejected(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "right password 1")

    response = await client.post(
        "/api/v1/auth/login", json={"email": "ada@example.org", "password": "wrong password"}
    )

    assert response.status_code == 401
    assert response.json()["type"].endswith("invalid-credentials")
    [failed] = await events(db, "auth.login_failed")
    assert failed.properties["reason"] == "invalid_credentials"


async def test_banned_user_cannot_log_in(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "right password 1").banned = True

    response = await client.post(
        "/api/v1/auth/login", json={"email": "ada@example.org", "password": "right password 1"}
    )

    assert response.status_code == 403
    assert response.json()["type"].endswith("account-disabled")


async def test_login_is_rate_limited_per_ip(client: httpx.AsyncClient, db: AsyncSession) -> None:
    body = {"email": "nobody@example.org", "password": "x"}
    statuses = [(await client.post("/api/v1/auth/login", json=body)).status_code for _ in range(11)]

    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429


async def test_refresh_rotates_tokens(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "right password 1")
    login = (
        await client.post(
            "/api/v1/auth/login", json={"email": "ada@example.org", "password": "right password 1"}
        )
    ).json()

    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
    )
    reused = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
    )

    assert refreshed.status_code == 200
    assert refreshed.json()["refresh_token"] != login["refresh_token"]
    assert reused.status_code == 401


async def test_logout_ends_session(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)
    await client.get("/api/v1/me", headers=user.headers)

    response = await client.post("/api/v1/auth/logout", headers=user.headers)

    assert response.status_code == 204
    assert user.token in auth.revoked
    [ended] = await events(db, "session.ended")
    assert ended.properties["reason"] == "logout"
    assert len(await events(db, "auth.logout")) == 1


async def test_forgot_password_never_reveals_accounts(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "right password 1")

    known = await client.post("/api/v1/auth/password/forgot", json={"email": "ada@example.org"})
    unknown = await client.post("/api/v1/auth/password/forgot", json={"email": "x@example.org"})

    assert known.status_code == unknown.status_code == 202
    assert auth.sent == [("recovery", "ada@example.org", "http://localhost:3000/reset-password")]


async def test_reset_password_with_recovery_session(
    client: httpx.AsyncClient, db: AsyncSession, auth: FakeAuthProvider
) -> None:
    auth.add_user("ada@example.org", "old password 1")
    recovery = auth.token_for("ada@example.org", method="recovery")

    weak = await client.post(
        "/api/v1/auth/password/reset",
        json={"password": "abcdefghij"},
        headers={"Authorization": f"Bearer {recovery}"},
    )
    ok = await client.post(
        "/api/v1/auth/password/reset",
        json={"password": "new password 2"},
        headers={"Authorization": f"Bearer {recovery}"},
    )

    assert weak.status_code == 422
    assert ok.status_code == 204
    assert auth.users["ada@example.org"].password == "new password 2"


async def test_reset_password_needs_a_token(client: httpx.AsyncClient, db: AsyncSession) -> None:
    response = await client.post("/api/v1/auth/password/reset", json={"password": "new password 2"})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


async def test_disabled_user_is_blocked_everywhere(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.ADMIN, status=UserStatus.DISABLED)

    response = await client.get("/api/v1/me", headers=user.headers)

    assert response.status_code == 403
    assert response.json()["type"].endswith("account-disabled")


async def test_update_profile_language(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)

    ok = await client.patch(
        "/api/v1/me",
        json={"preferred_language": "ar", "full_name": " Ada L. "},
        headers=user.headers,
    )
    bad = await client.patch("/api/v1/me", json={"preferred_language": "xx"}, headers=user.headers)

    assert ok.status_code == 200
    assert ok.json()["preferred_language"] == "ar"
    assert ok.json()["full_name"] == "Ada L."
    assert bad.status_code == 422
    assert bad.json()["type"].endswith("unknown-language")


async def test_languages_are_seeded(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user()

    response = await client.get("/api/v1/languages", headers=user.headers)

    items = {item["code"]: item for item in response.json()["items"]}
    assert set(items) == {"en", "fr", "ar", "zh-Hans"}
    assert items["ar"]["rtl"] is True
    assert items["fr"]["rtl"] is False
