#!/bin/bash
# Dead-symbol scan: references a test file keeps that the project no longer defines.
#
# Why this exists: in rev 4 three public functions were deleted or renamed while their
# references stayed (segment_has_text, session_changed, note_session_started). Each time the
# only signal was `blood check` rejecting the load, which prints `refused=1 listed=0 picked=0`
# — the same shape as "the filter matched nothing".
#
# TWO SOURCES, BECAUSE NEITHER IS COMPLETE. Measured on main.blood 361e3aba / main_tests.blood
# f6411cdf, not assumed:
#   * `blood check` catches unbound free functions and service names — it reports Speech 16×,
#     note_session_started 9×, session_changed 2×, with file:line.
#   * It does NOT catch a deleted FIELD. `s.segment_has_text` appears 9 times (main.blood:1871,
#     main_tests.blood:354/394/420/457/823/824/826/831) and `blood check` reports none of them.
#     A compiler-only scan therefore calls this tree cleaner than it is.
#   * A hand-written `name(` scan catches neither fields nor unqualified free calls — the first
#     version reported 55 dead symbols of which 52 were std, and the second passed a fixture
#     whose function had been deleted outright.
# So: compiler output for what it can see, plus an explicit reference scan for the fields a
# review proved deleted. The union is reported.
#
# STATUS IS THE RESULT: exit 1 when anything is unresolved, 0 when clean. A tool that prints
# DEAD and exits 0 is the same lie as `refused=1 picked=0`; `verify/rev4/selftest.sh` proves
# both directions against fixtures.
#
# KNOWN LIMITS, stated rather than implied:
#   * The deleted-field list is explicit, not inferred: a general field scan cannot tell a std
#     method from a deleted field, so each name is added when a review proves it deleted. That
#     maintenance cost is accepted on purpose.
#   * Comment lines are excluded from the field scan (`// What note_session_started used to
#     pin` is documentation). The exclusion was itself controlled: real calls at
#     main_tests.blood:838/1058/1063 still count.
#   * A symbol still bound but now meaning something else is a review question, not a scan one.
#   * Every flagged symbol prints file:line, because a count without lines is what let two
#     people disagree about 0 versus 8 for the same file.
#
# Usage: verify/rev4/dead_symbols.sh [project-dir]

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT="${1:-$(cd "$HERE/../.." && pwd)}"
cd "$PROJECT" || exit 90

export PATH="$HOME/.blood/bin:$PATH"
OUT="$(mktemp)"
DEAD="$(mktemp)"
trap 'rm -f "$OUT" "$DEAD"' EXIT

# ---- source 1: the compiler. Redirect, never pipe: `blood check | tail` reports tail's
# status, which is how a working check got reported as exit 0 twice in this project.
blood check >"$OUT" 2>&1
CHECK_RC=$?
grep '^\[load\] rejected unbound_name' "$OUT" |
  sed -E 's/^\[load\] rejected unbound_name: ([^ ]+) .*\(([a-z_]+\.blood)\) at ([^ ]+).*/DEAD  \1  \2  \3/' \
  >> "$DEAD"

# ---- source 2: deleted fields the compiler does not report. By reference (no trailing paren):
# `segment_has_text` is a field, so a call-site scan finds zero of its nine references.
TESTS="logic_tests.blood main_tests.blood record_tests.blood export_tests.blood"
for gone in segment_has_text; do
  for tests in $TESTS; do
    [ -f "$tests" ] || continue
    rg -n "^\s*[^/]*\b${gone}\b" "$tests" 2>/dev/null |
      sed -E "s|^([0-9]+):.*|DEAD  ${gone}  ${tests}  ${tests}:\1|"
  done
  # Production files too: main.blood:1871 is the read that keeps the frame from loading.
  for prod in main.blood logic.blood record.blood export.blood; do
    [ -f "$prod" ] || continue
    rg -n "^\s*[^/]*\b${gone}\b" "$prod" 2>/dev/null |
      sed -E "s|^([0-9]+):.*|DEAD  ${gone}  ${prod}  ${prod}:\1|"
  done
done >> "$DEAD"

sort -u "$DEAD" | grep '^DEAD' > "$DEAD.sorted" || true
cat "$DEAD.sorted"
COUNT=$(grep -c '^DEAD' "$DEAD.sorted" 2>/dev/null || true)

if [ "${COUNT:-0}" -gt 0 ]; then
  echo "dead-symbol scan: ${COUNT} unbound references"
  exit 1
fi
# A clean tree must also prove the check ran and passed, or "no unbound names" could mean
# "blood check never ran".
if [ "$CHECK_RC" -ne 0 ] || ! grep -q '^ok: check' "$OUT"; then
  echo "dead-symbol scan: check failed without naming an unbound symbol (exit=$CHECK_RC)"
  head -20 "$OUT"
  exit 1
fi
echo "dead-symbol scan: clean"
exit 0
