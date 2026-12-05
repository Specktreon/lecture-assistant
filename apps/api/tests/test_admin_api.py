import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.auth.models import Invitation, Role, User, UserRole, UserStatus
from tests.conftest import AppUser, MakeUser
from tests.fakes import FakeAuthProvider
from tests.helpers import audit


def invite_token(auth: FakeAuthProvider) -> str:
    kind, _email, link = auth.sent[-1]
    assert kind == "invite"
    return parse_qs(urlparse(link).query)["token"][0]


async def roles_of(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    return sorted(await db.scalars(select(UserRole.role).where(UserRole.user_id == user_id)))


# --- Invitations -------------------------------------------------------------------


async def test_admin_invites_teacher_who_activates(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)

    created = await client.post(
        "/api/v1/admin/invitations",
        json={"email": "Grace@Example.org", "role": "teacher"},
        headers=admin.headers,
    )

    assert created.status_code == 201
    assert created.json()["status"] == "pending"
    assert created.json()["email"] == "grace@example.org"
    token = invite_token(auth)
    assert auth.sent[-1][2].startswith("http://localhost:3000/accept-invite?token=")

    # The invitee follows the email link: Supabase signs them in with an invite session.
    session = auth.token_for("grace@example.org", method="invite")
    accepted = await client.post(
        "/api/v1/invitations/accept",
        json={"token": token, "full_name": "Grace Hopper", "password": "compiler 1952"},
        headers={"Authorization": f"Bearer {session}"},
    )

    assert accepted.status_code == 200, accepted.text
    me = accepted.json()
    assert me["roles"] == ["teacher"]
    assert me["full_name"] == "Grace Hopper"
    assert auth.users["grace@example.org"].password == "compiler 1952"
    teacher_id = uuid.UUID(me["id"])
    granted = await audit(db, "role.granted")
    assert [(a.actor_id, a.after) for a in granted] == [(admin.id, {"role": "teacher"})]
    assert len(await audit(db, "invitation.created")) == 1
    assert len(await audit(db, "invitation.accepted")) == 1

    # The teacher can now sign in and lands with the teacher role only.
    login = await client.post(
        "/api/v1/auth/login", json={"email": "grace@example.org", "password": "compiler 1952"}
    )
    me_again = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}
    )
    assert me_again.json()["roles"] == ["teacher"]
    assert await roles_of(db, teacher_id) == ["teacher"]

    listing = await client.get("/api/v1/admin/invitations", headers=admin.headers)
    assert listing.json()["items"][0]["status"] == "accepted"


async def test_invitation_cannot_be_reused_or_stolen(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    await client.post(
        "/api/v1/admin/invitations",
        json={"email": "grace@example.org", "role": "admin"},
        headers=admin.headers,
    )
    token = invite_token(auth)
    body = {"token": token, "full_name": "Mallory", "password": "stolen pass 1"}

    other: AppUser = await make_user(Role.STUDENT)
    stolen = await client.post("/api/v1/invitations/accept", json=body, headers=other.headers)
    wrong_token = await client.post(
        "/api/v1/invitations/accept",
        json={**body, "token": "x" * 43},
        headers={"Authorization": f"Bearer {auth.token_for('grace@example.org')}"},
    )
    grace = {"Authorization": f"Bearer {auth.token_for('grace@example.org', method='invite')}"}
    first = await client.post("/api/v1/invitations/accept", json=body, headers=grace)
    second = await client.post("/api/v1/invitations/accept", json=body, headers=grace)

    assert stolen.status_code == 404
    assert wrong_token.status_code == 404
    assert first.status_code == 200
    assert second.status_code == 404
    assert await roles_of(db, other.id) == ["student"]


async def test_expired_invitation_is_rejected(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    await client.post(
        "/api/v1/admin/invitations",
        json={"email": "grace@example.org", "role": "teacher"},
        headers=admin.headers,
    )
    await db.execute(update(Invitation).values(expires_at=now_utc() - timedelta(seconds=1)))
    await db.commit()

    response = await client.post(
        "/api/v1/invitations/accept",
        json={"token": invite_token(auth), "full_name": "Grace", "password": "compiler 1952"},
        headers={"Authorization": f"Bearer {auth.token_for('grace@example.org')}"},
    )

    assert response.status_code == 404
    listing = await client.get("/api/v1/admin/invitations", headers=admin.headers)
    assert listing.json()["items"][0]["status"] == "expired"


async def test_invited_user_gets_no_student_role_before_accepting(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    await client.post(
        "/api/v1/admin/invitations",
        json={"email": "grace@example.org", "role": "teacher"},
        headers=admin.headers,
    )

    me = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {auth.token_for('grace@example.org')}"}
    )

    assert me.json()["roles"] == []


async def test_cannot_invite_existing_user_or_twice(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    student: AppUser = await make_user(Role.STUDENT)

    existing = await client.post(
        "/api/v1/admin/invitations",
        json={"email": student.email, "role": "teacher"},
        headers=admin.headers,
    )
    first = await client.post(
        "/api/v1/admin/invitations",
        json={"email": "new@example.org", "role": "teacher"},
        headers=admin.headers,
    )
    again = await client.post(
        "/api/v1/admin/invitations",
        json={"email": "new@example.org", "role": "admin"},
        headers=admin.headers,
    )
    student_role = await client.post(
        "/api/v1/admin/invitations",
        json={"email": "s@example.org", "role": "student"},
        headers=admin.headers,
    )

    assert existing.status_code == 409
    assert existing.json()["type"].endswith("user-exists")
    assert first.status_code == 201
    assert again.status_code == 409
    assert again.json()["type"].endswith("already-invited")
    assert student_role.status_code == 422


# --- Users and roles ---------------------------------------------------------------


async def test_list_users_with_filters(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    await make_user(Role.STUDENT, email="ada@example.org")
    await make_user(Role.TEACHER, email="grace@example.org")
    await make_user(Role.STUDENT, status=UserStatus.DISABLED, email="eve@example.org")

    def emails(response: httpx.Response) -> set[str]:
        return {u["email"] for u in response.json()["items"]}

    everyone = await client.get("/api/v1/admin/users", headers=admin.headers)
    students = await client.get("/api/v1/admin/users?role=student", headers=admin.headers)
    disabled = await client.get("/api/v1/admin/users?status=disabled", headers=admin.headers)
    search = await client.get("/api/v1/admin/users?q=GRACE", headers=admin.headers)
    wildcard = await client.get("/api/v1/admin/users?q=%25", headers=admin.headers)
    paged = await client.get("/api/v1/admin/users?limit=2&offset=0", headers=admin.headers)

    assert everyone.json()["total"] == 4
    assert emails(students) == {"ada@example.org", "eve@example.org"}
    assert emails(disabled) == {"eve@example.org"}
    assert emails(search) == {"grace@example.org"}
    assert wildcard.json()["total"] == 0
    assert len(paged.json()["items"]) == 2
    assert paged.json()["total"] == 4


async def test_grant_and_revoke_roles_are_audited(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    user: AppUser = await make_user(Role.STUDENT)

    granted = await client.put(
        f"/api/v1/admin/users/{user.id}/roles/teacher", headers=admin.headers
    )
    again = await client.put(f"/api/v1/admin/users/{user.id}/roles/teacher", headers=admin.headers)
    revoked = await client.delete(
        f"/api/v1/admin/users/{user.id}/roles/student", headers=admin.headers
    )

    assert granted.json()["roles"] == ["student", "teacher"]
    assert again.status_code == 200
    assert revoked.json()["roles"] == ["teacher"]
    assert [(a.action, a.actor_id) for a in await audit(db)] == [
        ("role.granted", admin.id),
        ("role.revoked", admin.id),
    ]
    me = await client.get("/api/v1/me", headers=user.headers)
    assert me.json()["roles"] == ["teacher"]


async def test_admin_cannot_remove_own_admin_role_or_disable_self(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN, Role.TEACHER)

    own_admin = await client.delete(
        f"/api/v1/admin/users/{admin.id}/roles/admin", headers=admin.headers
    )
    own_teacher = await client.delete(
        f"/api/v1/admin/users/{admin.id}/roles/teacher", headers=admin.headers
    )
    disable_self = await client.patch(
        f"/api/v1/admin/users/{admin.id}", json={"status": "disabled"}, headers=admin.headers
    )

    assert own_admin.status_code == 409
    assert own_admin.json()["type"].endswith("self-lockout")
    assert own_teacher.status_code == 200
    assert disable_self.status_code == 409


async def test_other_admin_can_remove_an_admin(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    first: AppUser = await make_user(Role.ADMIN)
    second: AppUser = await make_user(Role.ADMIN)

    response = await client.delete(
        f"/api/v1/admin/users/{second.id}/roles/admin", headers=first.headers
    )

    assert response.json()["roles"] == []
    assert (await client.get("/api/v1/admin/users", headers=second.headers)).status_code == 403


async def test_disable_and_enable_account(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
    auth: FakeAuthProvider,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    user: AppUser = await make_user(Role.STUDENT)

    disabled = await client.patch(
        f"/api/v1/admin/users/{user.id}", json={"status": "disabled"}, headers=admin.headers
    )
    blocked = await client.get("/api/v1/me", headers=user.headers)
    enabled = await client.patch(
        f"/api/v1/admin/users/{user.id}", json={"status": "active"}, headers=admin.headers
    )
    allowed = await client.get("/api/v1/me", headers=user.headers)

    assert disabled.json()["status"] == "disabled"
    assert blocked.status_code == 403
    assert enabled.json()["status"] == "active"
    assert allowed.status_code == 200
    assert auth.users[user.email].banned is False
    actions = [a.action for a in await audit(db)]
    assert actions == ["user.disabled", "user.enabled"]
    [entry] = await audit(db, "user.disabled")
    assert entry.before == {"status": "active"}
    assert entry.ip_hash is not None
    assert entry.request_id is not None


async def test_unknown_user_is_404(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    missing = uuid.uuid4()

    responses = [
        await client.patch(
            f"/api/v1/admin/users/{missing}", json={"status": "disabled"}, headers=admin.headers
        ),
        await client.put(f"/api/v1/admin/users/{missing}/roles/teacher", headers=admin.headers),
        await client.delete(f"/api/v1/admin/users/{missing}/roles/teacher", headers=admin.headers),
    ]

    assert [r.status_code for r in responses] == [404, 404, 404]


# --- Audit log ---------------------------------------------------------------------


async def test_audit_log_lists_newest_first_with_paging(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    user: AppUser = await make_user(Role.STUDENT)
    for role in ("teacher", "admin"):
        await client.put(f"/api/v1/admin/users/{user.id}/roles/{role}", headers=admin.headers)
    await client.delete(f"/api/v1/admin/users/{user.id}/roles/admin", headers=admin.headers)

    page1 = (await client.get("/api/v1/admin/audit-log?limit=2", headers=admin.headers)).json()
    page2 = (
        await client.get(
            f"/api/v1/admin/audit-log?limit=2&before_id={page1['next_before_id']}",
            headers=admin.headers,
        )
    ).json()
    revoked = (
        await client.get("/api/v1/admin/audit-log?action=role.revoked", headers=admin.headers)
    ).json()

    assert [e["action"] for e in page1["items"]] == ["role.revoked", "role.granted"]
    assert page1["items"][0]["actor_email"] == admin.email
    assert [e["action"] for e in page2["items"]] == ["role.granted"]
    assert page2["next_before_id"] is None
    assert len(revoked["items"]) == 1


async def test_audit_log_is_append_only(
    client: httpx.AsyncClient,
    db: AsyncSession,
    make_user: MakeUser,
) -> None:
    admin: AppUser = await make_user(Role.ADMIN)
    user: AppUser = await make_user()
    await client.put(f"/api/v1/admin/users/{user.id}/roles/teacher", headers=admin.headers)

    with pytest.raises(DBAPIError, match="append-only"):
        await db.execute(text("update audit_log set action = 'x'"))
    await db.rollback()
    with pytest.raises(DBAPIError, match="append-only"):
        await db.execute(text("delete from audit_log"))
    await db.rollback()
    assert await db.scalar(select(User.id).where(User.id == user.id)) == user.id
