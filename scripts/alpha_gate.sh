#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

echo "[alpha] syntax"
python3 -m py_compile coder/webui/routes/boss_chat.py
node --check coder/webui/static/js/dashboard.js

echo "[alpha] benchmark tests"
pytest -q tests/test_benchmark.py tests/benchmark/test_snapshot.py

echo "[alpha] webui and orchestrator suite"
pytest -q \
  tests/test_control_center.py \
  tests/test_installer.py \
  tests/test_orchestrator.py \
  tests/test_parallel.py \
  tests/test_e2e_flow.py \
  tests/test_webui_agents.py \
  tests/test_webui_boss_chat.py \
  tests/test_webui_dashboard.py \
  tests/test_webui_git.py \
  tests/test_webui_orchestrator.py \
  tests/test_webui_roles.py \
  tests/test_webui_smoke.py \
  tests/test_webui_updates.py \
  tests/test_webui_workspace.py

echo "[alpha] local benchmark"
python3 -m coder.benchmark --quick --project "$ROOT" --no-probe || true

echo "[alpha] done"
