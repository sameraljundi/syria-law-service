#!/usr/bin/env bash
# Phase 4 GA checklist — run against production API URL after Phase 3 success.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

API="${ORCHESTRATOR_URL:?Set ORCHESTRATOR_URL to production API base URL}"

echo "==> Phase 4 GA preflight"
echo "API=$API"

PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then PY=python3; fi

"$PY" scripts/deploy/cloud_smoke.py --api "$API" --multiturn

echo ""
echo "Manual GA checklist (see plan Phase 4.10):"
echo "  [ ] Mac off — /ready still green (always-on embed)"
echo "  [ ] Google sign-in on Vercel prod URL"
echo "  [ ] Render Starter (no cold start after 30min idle)"
echo "  [ ] Legal disclaimer visible EN + AR"
echo "  [ ] Uptime monitor on /health"
echo "  [ ] Weekly cloud_smoke scheduled in CI"
