#!/usr/bin/env bash
# Run all migrations in order.
# Usage:   ./migrations/run_migrations.sh
# Docker:  docker compose exec postgres bash /migrations/run_migrations.sh

set -e

# FIX — no hardcoded password fallback; fail fast if POSTGRES_URL unset
if [ -z "$POSTGRES_URL" ]; then
  echo "❌ POSTGRES_URL is not set. Export it before running migrations."
  exit 1
fi

DIR="$(cd "$(dirname "$0")" && pwd)"

echo "▶ Migration 001 — laws table"
psql "$POSTGRES_URL" -f "$DIR/001_create_laws_table.sql"

echo "▶ Migration 002 — opportunities table"
psql "$POSTGRES_URL" -f "$DIR/002_create_opportunities_table.sql"

echo "▶ Migration 003 — extend enums"
psql "$POSTGRES_URL" -f "$DIR/003_extend_enums.sql"

echo "✅ All migrations complete."
