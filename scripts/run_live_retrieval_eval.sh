#!/usr/bin/env bash
# Run live retrieval eval against docker stack and optionally refresh baseline.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=backend
python3 tests/test_refinement_hybrid.py --eval-labels --live "$@"
if [[ "${WRITE_BASELINE:-0}" == "1" ]]; then
  python3 tests/test_refinement_hybrid.py --eval-labels --live --write-baseline
fi
