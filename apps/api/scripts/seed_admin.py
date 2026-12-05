"""Create the first admin (`make seed-admin EMAIL=...`).

Default: send a Supabase invitation email; the admin sets a password on the accept-invite
page. With SEED_ADMIN_PASSWORD set (local demo, E2E), create a verified account directly.
If the email already has a profile, the admin role is simply granted. Audited, actor null.
"""

import argparse
import asyncio
import os
import secrets
import sys
from datetime import timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lecture_assistant.analytics.service import now_utc
from lecture_assistant.audit.service import record_audit
from lecture_assistant.auth.models import Invitation, Role, User
from lecture_assistant.auth.provider import AuthProvider, GoTrueAuthProvider
from lecture_assistant.auth.service import grant_role
from lecture_assistant.core.config import Settings, get_settings
from lecture_assistant.core.db import create_engine, create_sessionmaker
from lecture_assistant.core.hashing import token_hash


async def seed_admin(
    db: AsyncSession,
    provider: AuthProvider,
    settings: Settings,
    email: str,
    password: str | None,
) -> str:
    email = email.strip().lower()
    existing = await db.scalar(select(User).where(func.lower(User.email) == email))
    if existing is not None:
        await grant_role(db, existing.id, Role.ADMIN, actor_id=None)
        await db.commit()
        return "granted"

    if password:
        user_id = await provider.create_confirmed_user(email, password)
        db.add(User(id=user_id, email=email, full_name="Administrator"))
        await db.flush()
        record_audit(
            db,
            actor_id=None,
            action="user.created",
            target_type="user",
            target_id=user_id,
            after={"via": "seed_admin"},
        )
        await grant_role(db, user_id, Role.ADMIN, actor_id=None)
        await db.commit()
        return "created"

    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        email=email,
        role=Role.ADMIN.value,
        token_hash=token_hash(token),
        invited_by=None,
        expires_at=now_utc() + timedelta(days=settings.invitation_ttl_days),
    )
    db.add(invitation)
    await db.flush()
    await provider.invite(email, f"{settings.app_base_url}/accept-invite?token={token}")
    record_audit(
        db,
        actor_id=None,
        action="invitation.created",
        target_type="invitation",
        target_id=invitation.id,
        after={"email": email, "role": Role.ADMIN.value, "via": "seed_admin"},
    )
    await db.commit()
    return "invited"


async def _main(email: str) -> str:
    settings = get_settings()
    engine = create_engine(settings)
    async with httpx.AsyncClient() as http:
        provider = GoTrueAuthProvider(
            settings.supabase_url,
            settings.supabase_anon_key.get_secret_value(),
            settings.supabase_service_role_key.get_secret_value(),
            http,
        )
        async with create_sessionmaker(engine)() as db:
            result = await seed_admin(
                db, provider, settings, email, os.environ.get("SEED_ADMIN_PASSWORD") or None
            )
    await engine.dispose()
    return result


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", required=True)
    args = parser.parse_args(argv)
    result = asyncio.run(_main(args.email))
    messages = {
        "granted": "Existing user is now an admin.",
        "created": "Admin account created; sign in with SEED_ADMIN_PASSWORD.",
        "invited": "Invitation sent; open the email to set a password.",
    }
    sys.stdout.write(messages[result] + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
