"""Uploaded recordings and lecture slides (Milestone L, ADR 0030).

A recording session can be `uploading` while a teacher sends an existing recording;
`lecture_slides` keeps one PDF per lecture with the text of each page.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-09 16:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_recording_sessions_status"), "recording_sessions", type_="check")
    op.create_check_constraint(
        op.f("ck_recording_sessions_status"),
        "recording_sessions",
        "status in ('live', 'paused', 'ended', 'uploading')",
    )
    op.create_table(
        "lecture_slides",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("lecture_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("checksum", sa.Text(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("pages", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("uploaded_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["lecture_id"],
            ["lectures.id"],
            name=op.f("fk_lecture_slides_lecture_id_lectures"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["uploaded_by"],
            ["users.id"],
            name=op.f("fk_lecture_slides_uploaded_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lecture_slides")),
        sa.UniqueConstraint("lecture_id", name=op.f("uq_lecture_slides_lecture_id")),
    )
    # Same defense in depth as 0001: RLS on, nothing for Supabase's public client roles.
    op.execute("alter table public.lecture_slides enable row level security")
    op.execute(
        """
        do $do$
        declare r text;
        begin
          foreach r in array array['anon', 'authenticated'] loop
            if exists (select 1 from pg_roles where rolname = r) then
              execute format('revoke all on public.lecture_slides from %I', r);
            end if;
          end loop;
        end
        $do$;
        """
    )


def downgrade() -> None:
    op.drop_table("lecture_slides")
    op.execute("delete from recording_sessions where status = 'uploading'")
    op.drop_constraint(op.f("ck_recording_sessions_status"), "recording_sessions", type_="check")
    op.create_check_constraint(
        op.f("ck_recording_sessions_status"),
        "recording_sessions",
        "status in ('live', 'paused', 'ended')",
    )
