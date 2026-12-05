import httpx
from scripts.seed_admin import seed_admin
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.auth.models import Invitation, Role, UserRole
from lecture_assistant.core.config import Settings
from tests.conftest import AppUser, MakeUser
from tests.fakes import FakeAuthProvider
from tests.helpers import audit


async def test_creates_admin_with_password(
    db: AsyncSession, auth: FakeAuthProvider, settings: Settings, client: httpx.AsyncClient
) -> None:
    result = await seed_admin(db, auth, settings, "Root@Example.org", "a strong pass 1")

    assert result == "created"
    login = await client.post(
        "/api/v1/auth/login", json={"email": "root@example.org", "password": "a strong pass 1"}
    )
    me = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}
    )
    assert me.json()["roles"] == ["admin"]
    assert [(a.action, a.actor_id) for a in await audit(db)] == [
        ("user.created", None),
        ("role.granted", None),
    ]


async def test_invites_admin_without_password(
    db: AsyncSession, auth: FakeAuthProvider, settings: Settings
) -> None:
    result = await seed_admin(db, auth, settings, "root@example.org", None)

    assert result == "invited"
    invitation = await db.scalar(select(Invitation))
    assert invitation is not None
    assert (invitation.role, invitation.invited_by) == ("admin", None)
    assert auth.sent[-1][0] == "invite"


async def test_grants_admin_to_existing_user(
    db: AsyncSession,
    auth: FakeAuthProvider,
    settings: Settings,
    make_user: MakeUser,
) -> None:
    user: AppUser = await make_user(Role.STUDENT)

    assert await seed_admin(db, auth, settings, user.email.upper(), None) == "granted"
    roles = set(await db.scalars(select(UserRole.role).where(UserRole.user_id == user.id)))
    assert roles == {Role.STUDENT.value, Role.ADMIN.value}
