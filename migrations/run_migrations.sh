#!/usr/bin/env bash
# Run all National Law Service Postgres migrations in order.
# Usage:   ./migrations/run_migrations.sh
# Docker:  docker compose exec postgres bash /migrations/run_migrations.sh

set -euo pipefail

if [ -z "${POSTGRES_URL:-}" ]; then
  echo "❌ POSTGRES_URL is not set. Export it before running migrations."
  exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"

echo "▶ Migration 001 — laws table"
psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$DIR/001_create_laws_table.sql"

echo "▶ Migration 003 — canonical_id"
psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$DIR/003_canonical_id.sql"

echo "▶ Migration 005 — extend laws catalog"
psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$DIR/005_laws_catalog_extend.sql"

echo "▶ Migration 006 — national law lifecycle, article versioning & WORM ledger"
psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$DIR/006_national_law_lifecycle.sql"

echo "▶ Migration 007 — alias list on laws"
psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$DIR/007_law_aliases_on_laws.sql"

echo "✅ All migrations complete."
