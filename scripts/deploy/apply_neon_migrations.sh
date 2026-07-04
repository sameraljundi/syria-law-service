#!/usr/bin/env bash
# Apply Postgres migrations 001–005 to Neon (or any POSTGRES_URL).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
: "${POSTGRES_URL:?Set POSTGRES_URL}"

PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY=python3; fi

echo "==> init_db (orchestrator sessions, query_audit)..."
POSTGRES_URL="$POSTGRES_URL" PYTHONPATH=backend "$PY" -c "from orchestrator.db import init_db; init_db(); print('init_db OK')"

for f in "$ROOT"/migrations/00*.sql "$ROOT"/migrations/005*.sql; do
  [[ -f "$f" ]] || continue
  echo "==> $f"
  psql "$POSTGRES_URL" -v ON_ERROR_STOP=1 -f "$f"
done
echo "Migrations complete."
