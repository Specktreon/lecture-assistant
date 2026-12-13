#!/usr/bin/env sh
# Nightly database backup for the free hosting setup (ADR 0031). The free Supabase plan
# keeps no backups, so this dumps our tables (public) and the accounts (auth) to the
# server's disk and keeps 7 days. Copy a dump off the server now and then too.
#
# Install on the server (as the user that runs docker), e.g. at 03:30 every night:
#   crontab -e
#   30 3 * * * /home/ubuntu/lecture-assistant/infra/production/scripts/backup.sh
#
# It reads DATABASE_URL from infra/production/.env and runs pg_dump in a throwaway
# postgres:17 container, so nothing needs installing on the server.
set -eu

HERE="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-$HOME/backups}"
KEEP_DAYS="${KEEP_DAYS:-7}"

url="$(grep '^DATABASE_URL=' "$HERE/.env" | cut -d= -f2-)"
# pg_dump wants a plain libpq URL: no SQLAlchemy driver suffix, and libpq's name for
# asyncpg's `ssl` parameter.
DATABASE_URL="$(printf '%s' "$url" |
  sed -e 's#^postgresql+asyncpg://#postgresql://#' -e 's#\([?&]\)ssl=#\1sslmode=#')"
export DATABASE_URL

# Dumps hold personal data and password hashes: readable by this user only.
umask 077
mkdir -p "$BACKUP_DIR"
file="$BACKUP_DIR/lecture-assistant-$(date -u +%Y%m%d-%H%M%S).dump"
docker run --rm --network host -e DATABASE_URL postgres:17-alpine \
  sh -c 'pg_dump --format=custom --no-owner --schema=public --schema=auth --dbname="$DATABASE_URL"' \
  > "$file.partial"
mv "$file.partial" "$file"
find "$BACKUP_DIR" -name 'lecture-assistant-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "backup written: $file"
