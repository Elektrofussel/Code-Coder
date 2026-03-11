#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

STAMP="$(date +%Y%m%dT%H%M%S)"
OUTDIR="$ROOT/.artifacts/e2e-matrix/$STAMP"
mkdir -p "$OUTDIR"

declare -a RESULTS=()

run_case() {
  local name="$1"
  shift
  local logfile="$OUTDIR/${name}.log"
  echo "[matrix] $name"
  if "$@" >"$logfile" 2>&1; then
    RESULTS+=("{\"name\":\"$name\",\"status\":\"passed\",\"log\":\"$logfile\"}")
  else
    cat "$logfile"
    RESULTS+=("{\"name\":\"$name\",\"status\":\"failed\",\"log\":\"$logfile\"}")
    printf '{\n  "generatedAt": "%s",\n  "status": "failed",\n  "cases": [\n    %s\n  ]\n}\n' \
      "$(date --iso-8601=seconds)" \
      "$(IFS=,; echo "${RESULTS[*]}")" >"$OUTDIR/summary.json"
    exit 1
  fi
}

run_case syntax python3 -m py_compile coder/*.py
run_case unit python3 -m unittest discover -s tests
run_case e2e_handoffs python3 -m unittest tests.test_e2e_flow.EndToEndFlowTest.test_init_and_run_multi_loop_handoffs
run_case e2e_recover python3 -m unittest tests.test_e2e_flow.EndToEndFlowTest.test_run_auto_recovers_blocked_boss_review_inline
run_case e2e_pause python3 -m unittest tests.test_e2e_flow.EndToEndFlowTest.test_run_applies_pause_request_on_safe_stage_boundary

printf '{\n  "generatedAt": "%s",\n  "status": "passed",\n  "cases": [\n    %s\n  ]\n}\n' \
  "$(date --iso-8601=seconds)" \
  "$(IFS=,; echo "${RESULTS[*]}")" >"$OUTDIR/summary.json"

ln -sfn "$OUTDIR" "$ROOT/.artifacts/e2e-matrix/latest"
echo "[matrix] summary: $OUTDIR/summary.json"
