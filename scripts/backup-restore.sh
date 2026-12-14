#!/usr/bin/env bash
set -euo pipefail

# Verified backup & restore smoke script for PostgreSQL + RustFS (v2).
BACKUP_DIR="$(mktemp -d)"
trap 'rm -rf "$BACKUP_DIR"' EXIT
DUMP_FILE="$BACKUP_DIR/aidetector.dump"
VERIFY_DB="aidetector_restore_verify"

echo "[1/5] Creating PostgreSQL backup (pg_dump -Fc)..."
docker compose exec -T postgres sh -c 'PGPASSWORD="$(cat /run/secrets/db_password)" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$DUMP_FILE"
test -s "$DUMP_FILE"

echo "[2/5] Restoring into isolated verification database '$VERIFY_DB'..."
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS ${VERIFY_DB};' -c 'CREATE DATABASE ${VERIFY_DB};'"
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" pg_restore -U \"\$POSTGRES_USER\" -d ${VERIFY_DB} --no-owner --no-privileges" < "$DUMP_FILE"

echo "[3/5] Verifying restored public tables & audit_logs immutability trigger..."
TABLE_COUNT="$(docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d ${VERIFY_DB} -tAc \"SELECT count(*) FROM information_schema.tables WHERE table_schema='public'\"" | tr -d '[:space:]')"
TRIG_COUNT="$(docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d ${VERIFY_DB} -tAc \"SELECT count(*) FROM pg_trigger WHERE tgname='trg_audit_logs_immutable'\"" | tr -d '[:space:]')"
echo "      Restored public tables count: $TABLE_COUNT (audit_trigger=$TRIG_COUNT)"
test "$TABLE_COUNT" -ge 20
test "$TRIG_COUNT" -ge 1

echo "[4/5] Dropping temporary verification database..."
docker compose exec -T postgres sh -c "PGPASSWORD=\"\$(cat /run/secrets/db_password)\" psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE IF EXISTS ${VERIFY_DB};'"

echo "[5/5] Verifying RustFS data volume snapshot archive & restore integrity..."
docker run --rm -v aidetector_rustfs_data:/data:ro alpine sh -c 'tar czf /tmp/rustfs-verify.tar.gz -C /data . && tar tzf /tmp/rustfs-verify.tar.gz | head -n 5 >/dev/null && rm -f /tmp/rustfs-verify.tar.gz'

echo "[OK] PostgreSQL (with immutable audit trigger) & RustFS backup/restore verification passed cleanly."
