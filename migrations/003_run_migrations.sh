#!/usr/bin/env bash
# Run National Law Service Postgres migrations with local dev fallback URL.
# Usage: ./migrations/003_run_migrations.sh

set -euo pipefail

PGURL="${POSTGRES_URL:-postgresql://postgres:securepassword123@localhost:5432/sovereign_legal_db}"
DIR="$(cd "$(dirname "$0")" && pwd)"

POSTGRES_URL="$PGURL" bash "$DIR/run_migrations.sh"
