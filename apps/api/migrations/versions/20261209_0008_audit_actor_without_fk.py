"""Audit log: keep the actor id without a foreign key (Milestone K, ADR 0029).

Deleting an account must not rewrite the append-only audit log, so `actor_id` no
longer references `users`; an erased user's rows keep their pseudonymous id.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09 03:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("fk_audit_log_actor_id_users"), "audit_log", type_="foreignkey")


def downgrade() -> None:
    # NOT VALID: rows of erased users cannot be changed (the log is append-only).
    op.execute(
        "alter table audit_log add constraint fk_audit_log_actor_id_users "
        "foreign key (actor_id) references users (id) on delete set null not valid"
    )
