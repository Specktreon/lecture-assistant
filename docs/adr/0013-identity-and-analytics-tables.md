# 0013. Identity, audit and analytics tables

- Status: accepted
- Date: 2026-12-05

## Context

Milestone C creates the first tables (blueprint section 8): `users`, `user_roles`,
`invitations`, `audit_log`, `user_sessions`, `analytics_events`, plus `languages`,
`institutions` and `system_settings`. Alembic owns the `public` schema.

## Decision

- **No explicit schema** on SQLAlchemy metadata (`public` is the default), so Alembic's
  autogenerate compares foreign keys correctly. A constraint naming convention keeps
  migration names stable. `alembic check` must report no drift.
- **`users.id`** equals the Supabase Auth user id (no FK into the `auth` schema, which we
  do not own). Email is unique case-insensitively (`lower(email)` index).
- **`audit_log`** is append-only: a trigger rejects `UPDATE` and `DELETE`. Rows store the
  actor, action, target, before/after JSON, a keyed hash of the IP and the request id.
- **`analytics_events`** is range-partitioned by month on `occurred_at`; primary key and
  the idempotency key are `(id, occurred_at)` and `(event_id, occurred_at)` because
  Postgres requires the partition key in unique constraints. The SQL function
  `ensure_analytics_partition(month)` creates a partition with RLS on; the migration
  creates last month to two months ahead, and the worker cron runs it daily (and at
  start-up) for the next two months. Events older than 7 days or more than 5 minutes in
  the future are dropped, so they always land in an existing partition.
- **`user_sessions`:** at most one open session per user (partial unique index); a
  request after 30 min of inactivity closes it as `timeout` and opens a new one.
  `last_seen_at` is written at most once a minute.
- **RLS** is enabled on every table with no policies, and privileges are revoked from
  Supabase's `anon` and `authenticated` roles when they exist (rule 3).
- Tests run against a real Postgres 17 (`TEST_DATABASE_URL`); CI uses a service
  container and fails if the database is missing.

## Consequences

- Dropping old analytics data (13 months) is a cheap `DROP TABLE` of a partition; the
  retention job comes with the rollups.
- Fixing a wrong audit row needs a superuser and a deliberate trigger change, which is the
  point.
