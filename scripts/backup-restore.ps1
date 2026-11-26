$ErrorActionPreference = "Stop"

# Verified backup & restore smoke script for PostgreSQL.
# Runs binary pg_dump / pg_restore cleanly inside postgres container (avoiding PowerShell text-encoding pipes).

$shScript = @'
set -euo pipefail
DUMP_FILE="/tmp/aidetector_verify.dump"
VERIFY_DB="aidetector_restore_verify"
PGPASS="$(cat /run/secrets/db_password)"
export PGPASSWORD="$PGPASS"

trap 'rm -f "$DUMP_FILE"; psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $VERIFY_DB;" >/dev/null 2>&1 || true' EXIT

echo "[1/4] Creating PostgreSQL custom-format backup (pg_dump -Fc)..."
pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$DUMP_FILE"
DUMP_SIZE="$(wc -c < "$DUMP_FILE")"
echo "      Backup created: $DUMP_FILE ($DUMP_SIZE bytes)"
test "$DUMP_SIZE" -gt 1024

echo "[2/4] Provisioning isolated verification DB '$VERIFY_DB' and restoring dump..."
psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $VERIFY_DB;" -c "CREATE DATABASE $VERIFY_DB;"
pg_restore -U "$POSTGRES_USER" -d "$VERIFY_DB" --no-owner --no-privileges "$DUMP_FILE"

echo "[3/4] Verifying restored tables & Alembic version..."
TABLE_COUNT="$(psql -U "$POSTGRES_USER" -d "$VERIFY_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'" | tr -d '[:space:]')"
ALEMBIC_VER="$(psql -U "$POSTGRES_USER" -d "$VERIFY_DB" -tAc "SELECT version_num FROM alembic_version" | tr -d '[:space:]')"
echo "      Restored public tables: $TABLE_COUNT (alembic_version=$ALEMBIC_VER)"
test "$TABLE_COUNT" -ge 7

echo "[4/4] Cleaning up verification database and temporary dump..."
'@

($shScript -replace "`r`n", "`n") | docker compose exec -T postgres sh
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "[OK] PostgreSQL backup & restore verification passed cleanly."
