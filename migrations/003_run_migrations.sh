#!/usr/bin/env bash
# Run all migrations in order.
# Usage: ./migrations/003_run_migrations.sh
# Or from docker-compose:
#   docker compose exec postgres bash /migrations/003_run_migrations.sh

set -e
PGURL="${POSTGRES_URL:-postgresql://postgres:securepassword123@localhost:5432/sovereign_legal_db}"
DIR="$(cd "$(dirname "$0")" && pwd)"

echo "▶ Migration 001 — laws table"
psql "$PGURL" -f "$DIR/001_create_laws_table.sql"

echo "▶ Migration 002 — opportunities table"
psql "$PGURL" -f "$DIR/002_create_opportunities_table.sql"

echo "✅ All migrations complete."
