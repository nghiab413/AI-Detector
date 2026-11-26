#!/usr/bin/env bash
set -euo pipefail

# Verified backup & restore smoke script for PostgreSQL.
BACKUP_DIR="$(mktemp -d)"
trap 'rm -rf "$BACKUP_DIR"' EXIT
DUMP_FILE="$BACKUP_DIR/aidetector.dump"
VERIFY_DB="aidetector_restore_verify"

echo "[1/4] Creating PostgreSQL backup (pg_dump -Fc)..."
docker compose exec -T postgres sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$DUMP_FILE"
test -s "$DUMP_FILE"

echo "[2/4] Restoring into isolated verification database '$VERIFY_DB'..."
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS ${VERIFY_DB};' -c 'CREATE DATABASE ${VERIFY_DB};'"
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" pg_restore -U \"\$POSTGRES_USER\" -d ${VERIFY_DB} --no-owner --no-privileges" < "$DUMP_FILE"

echo "[3/4] Verifying restored public tables..."
TABLE_COUNT="$(docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d ${VERIFY_DB} -tAc \"SELECT count(*) FROM information_schema.tables WHERE table_schema='public'\"" | tr -d '[:space:]')"
echo "      Restored public tables count: $TABLE_COUNT"
test "$TABLE_COUNT" -ge 7

echo "[4/4] Dropping temporary verification database..."
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS ${VERIFY_DB};'"

echo "[OK] PostgreSQL backup & restore verification passed cleanly."
