#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

export LAW_SERVICE_STORAGE="sqlite"
export LAW_SERVICE_SQLITE_PATH="${LAW_SERVICE_SQLITE_PATH:-data/national_law_service.sqlite}"
export LAW_SERVICE_DEMO_MODE="${LAW_SERVICE_DEMO_MODE:-1}"
export LAW_SERVICE_CENTRAL_API_KEY="${LAW_SERVICE_CENTRAL_API_KEY:-demo-central-key}"
export LAW_SERVICE_GOV_ECONOMY_API_KEY="${LAW_SERVICE_GOV_ECONOMY_API_KEY:-demo-gov-economy-key}"
export LAW_SERVICE_GOV_FINANCE_API_KEY="${LAW_SERVICE_GOV_FINANCE_API_KEY:-demo-gov-finance-key}"
export LAW_SERVICE_SEMI_GOV_API_KEY="${LAW_SERVICE_SEMI_GOV_API_KEY:-demo-semi-gov-key}"
export LAW_SERVICE_PRIVATE_API_KEY="${LAW_SERVICE_PRIVATE_API_KEY:-demo-private-key}"
export PORT="${PORT:-8015}"
export PYTHONPATH="backend"

if [[ ! -f "$LAW_SERVICE_SQLITE_PATH" ]]; then
  uv run --no-project --python 3.12 --with numpy --with pydantic --with pyyaml \
    python scripts/seed_demo_laws.py --db "$LAW_SERVICE_SQLITE_PATH"
fi

echo "============================================================"
echo "National Law Service Dashboard: http://127.0.0.1:${PORT}/dashboard/"
echo "OpenAPI Docs:                   http://127.0.0.1:${PORT}/docs"
echo "Demo Keys:"
echo "  central_authority : ${LAW_SERVICE_CENTRAL_API_KEY}"
echo "  gov_economy       : ${LAW_SERVICE_GOV_ECONOMY_API_KEY}"
echo "  gov_finance       : ${LAW_SERVICE_GOV_FINANCE_API_KEY}"
echo "  semi_gov          : ${LAW_SERVICE_SEMI_GOV_API_KEY}"
echo "  private           : ${LAW_SERVICE_PRIVATE_API_KEY}"
echo "============================================================"

exec uv run --no-project --python 3.12 \
  --with fastapi \
  --with "uvicorn[standard]" \
  --with httpx \
  --with pyyaml \
  --with numpy \
  --with pydantic \
  --with cryptography \
  uvicorn law_service.interfaces.http.app:create_app \
  --factory --host 127.0.0.1 --port "$PORT"
