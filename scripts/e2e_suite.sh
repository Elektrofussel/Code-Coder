#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[e2e] syntax"
python3 -m py_compile coder/*.py

echo "[e2e] tests"
python3 -m unittest discover -s tests

echo "[e2e] matrix"
bash scripts/e2e_matrix.sh

echo "[e2e] done"
