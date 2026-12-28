#!/bin/bash
# The one command to run before accepting this refactor. Exit nonzero on any failure.
#
#   verify/gate.sh              everything
#   verify/gate.sh --no-build   skip the .app build (uses the last bundle report)
#   verify/gate.sh --fast       unit tests, contract suites, claims only (no A/B, no build)
#
# What it runs, in order, and what it refuses:
#   1. the daemon's unit tests (tools/test_*.py) — the implementer's own
#   2. verify/'s contract suites: bundle, CI contract, cache fallback, vocabulary delivery
#   3. swift test (the app's own)
#   4. scripts/test.sh — the repo's gate, exactly as CI runs it
#   5. the A/B comparison: verify/measure.py for old and new, then verify/compare.py, which
#      refuses unless the two sides ran different code on identical audio/reference/scoring
#   6. the claims ledger: every claim's artifact exists and its hashes match disk
#
# Ports: every daemon runs on a free ephemeral port. Port 8000 is refused outright.
# Models: one at a time. The A/B runs the old daemon, stops it, then the new one.

set -uo pipefail
cd "$(dirname "$0")/.."
VERIFY="$PWD/verify"
PY="${VERIFY_PYTHON:-/tmp/cicada-verify/venv/bin/python}"
EVIDENCE="$VERIFY/evidence"
mkdir -p "$EVIDENCE"
FAST=0
BUILD=1
for arg in "$@"; do
  case "$arg" in
    --fast) FAST=1 ;;
    --no-build) BUILD=0 ;;
    *) echo "unknown option $arg" >&2; exit 2 ;;
  esac
done

fail=0
step() { printf '\n=== %s ===\n' "$*"; }
ok()   { printf 'PASS  %s\n' "$*"; }
bad()  { printf 'FAIL  %s\n' "$*"; fail=1; }

# No daemon may outlive the step that started it. A stray on 8000 can answer for the live daemon
# and make a later measurement look like someone else's; a stray on an ephemeral port means a
# suite's cleanup did not run. The baseline is taken once, so the user's own Cicada app holding
# 8000 before the gate is not reported as a leak.
LEAK_BASE="$EVIDENCE/leak-baseline.json"
"$PY" "$VERIFY/leaks.py" baseline "$LEAK_BASE" || true
STEP_NAME="startup"
check_leaks() {  # step-name
  if ! "$PY" "$VERIFY/leaks.py" check "$LEAK_BASE" --step "$1" 2>&1 | tee -a "$EVIDENCE/leaks.log"; then
    bad "leaked process after: $1"
    return 1
  fi
  return 0
}

step "1/6 daemon unit tests"
STEP_NAME="1/6 daemon unit tests"
if /opt/homebrew/bin/uv run --with httpx --with fastapi --with python-multipart \
     --with soundfile --with numpy python3 -m unittest discover -s tools -p 'test_*.py' \
     > "$EVIDENCE/unit.log" 2>&1; then ok "tools/test_*.py"; else bad "tools/test_*.py (see $EVIDENCE/unit.log)"; fi
check_leaks "$STEP_NAME"

step "2/6 verify contract suites"
STEP_NAME="2/6 verify contract suites"
run_suite() {  # name file report-name
  local name="$1" file="$2" report="$3" log="$EVIDENCE/$3.log"
  local rc=0
  VERIFY_TARGET=new "$PY" -m pytest "$VERIFY/$file" -q > "$log" 2>&1 || rc=$?
  if [[ "$rc" == 0 ]]; then ok "$name"; else bad "$name (see $log)"; fi
  # One writer for reports: it parses every count, derives ok from all of them, and refuses to
  # write when its numbers disagree with the log's own summary line.
  "$PY" "$VERIFY/report.py" "$log" "$EVIDENCE/$3.json" "$name" > /dev/null || true
}
run_suite "vocabulary delivery (300 terms, two heard forms)" test_vocabulary_delivery.py vocabulary-report
check_leaks "$STEP_NAME / vocabulary delivery"
if [[ "$BUILD" == 1 ]]; then
  run_suite "bundle from a fresh archive" test_bundle.py bundle-report
  check_leaks "$STEP_NAME / bundle"
else
  [[ -f "$EVIDENCE/bundle-report.json" ]] && ok "bundle (reused report)" || bad "bundle report missing"
fi
run_suite "CI runs the Python suite" test_ci_runs_python_suite.py ci-report
check_leaks "$STEP_NAME / CI contract"
run_suite "cache fallback fails closed" test_cache_fallback.py cache-fallback-report
check_leaks "$STEP_NAME / cache fallback"

step "3/6 swift test"
STEP_NAME="3/6 swift test"
# Through the repo's own wrapper: bare `swift test` cannot find the CLT's Testing framework here
# (scripts/test.sh passes -F/-Xlinker flags for exactly that reason).
if scripts/test.sh --skip-python > "$EVIDENCE/swift-test.log" 2>&1; then
  ok "swift test"
else
  # scripts/test.sh may not support --skip-python; fall back to its documented invocation.
  if scripts/test.sh > "$EVIDENCE/swift-test.log" 2>&1; then ok "swift test"; else bad "swift test (see $EVIDENCE/swift-test.log)"; fi
fi
check_leaks "$STEP_NAME"

step "4/6 scripts/test.sh"
STEP_NAME="4/6 scripts/test.sh"
if scripts/test.sh > "$EVIDENCE/test-sh.log" 2>&1; then ok "scripts/test.sh"; else bad "scripts/test.sh (see $EVIDENCE/test-sh.log)"; fi
check_leaks "$STEP_NAME"

step "5/6 A/B comparison"
STEP_NAME="5/6 A/B comparison"
if [[ "$FAST" == 1 ]]; then
  echo "skipped (--fast)"
else
  # One model at a time: old, stop, then new.
  if "$PY" "$VERIFY/measure.py" cer --side old >> "$EVIDENCE/measure.log" 2>&1; then
    ok "measured old"
  else
    bad "measure old (see $EVIDENCE/measure.log)"
  fi
  if "$PY" "$VERIFY/measure.py" cer --side new >> "$EVIDENCE/measure.log" 2>&1; then
    ok "measured new"
  else
    bad "measure new (see $EVIDENCE/measure.log)"
  fi
  if "$PY" "$VERIFY/compare.py" --latest | tee "$EVIDENCE/compare.txt"; then
    ok "comparison accepted"
  else
    bad "comparison refused (see above)"
  fi
  check_leaks "$STEP_NAME"
fi

step "6/6 claims ledger"
STEP_NAME="6/6 claims ledger"
if "$PY" "$VERIFY/check_claims.py" | tee "$EVIDENCE/claims.txt"; then ok "claims"; else bad "claims (see $EVIDENCE/claims.txt)"; fi
check_leaks "$STEP_NAME"

printf '\n'
if [[ "$fail" == 0 ]]; then
  echo "GATE PASSED"
else
  echo "GATE FAILED (see the FAIL lines above and verify/evidence/)"
fi
exit "$fail"
