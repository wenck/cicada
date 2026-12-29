#!/bin/bash
# Copy-back watch: the three steps the supervisor ordered, in order, with the stop condition
# enforced by control flow rather than by memory.
#
#   1. the new main.blood / main_tests.blood hashes, and whether the rest are unchanged;
#   2. blood check three-part (EXIT=0, first line `ok: check`, zero `rejected`), and blood test
#      with picked / refused / failed;
#   3. ONLY THEN the seven-line gate.
#
# If step 2 shows picked=0 the script stops and never reaches step 3. A green bundle over a dead
# suite is the false-green this whole revision has been chasing, so the ordering is the check.
#
# Usage: verify/rev4/watch.sh [--run-gate]
# Without --run-gate it stops after step 2 even when step 2 passes; the gate is opt-in so a
# watch loop cannot accidentally produce a build.

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# Derived, never hard-coded: this checkout is not always at one absolute path.
PROJECT="$(cd "$HERE/../.." && pwd)"
export PATH="$HOME/.blood/bin:$PATH"
cd "$PROJECT" || exit 90
STAMP="$(date +%H:%M:%S)"
echo "== copy-back watch at $STAMP =="

# ---------------------------------------------------------------- step 1
echo
echo "-- step 1: hashes --"
WATCHED="main.blood main_tests.blood logic.blood logic_tests.blood record.blood record_tests.blood
         native.blood native/asr.m native/audio.m native/mac_host.m native/overlay.m native/record.m
         package.blood scripts/bundle.sh"
CHANGED=0
for f in $WATCHED; do
  if [ -f "$f" ]; then
    h="$(shasum -a 256 "$f" | cut -c1-8)"
    printf '%-24s %s  %s lines\n' "$f" "$h" "$(wc -l < "$f" | tr -d ' ')"
  else
    printf '%-24s MISSING\n' "$f"
  fi
done
echo "native/speech.m: $([ -f native/speech.m ] && echo "PRESENT ($(shasum -a 256 native/speech.m | cut -c1-8)) — must be deleted" || echo 'absent (correct)')"

# ---------------------------------------------------------------- step 2
echo
echo "-- step 2: check and test --"
blood check >/tmp/watch-check.txt 2>&1; CHECK_RC=$?
CHECK_FIRST="$(head -1 /tmp/watch-check.txt)"
CHECK_REJ="$(grep -c '^\[load\] rejected' /tmp/watch-check.txt || true)"
echo "check: EXIT=$CHECK_RC first='$CHECK_FIRST' rejected=${CHECK_REJ:-0}"

BLOOD_NO_VERDICT_CACHE=1 blood test >/tmp/watch-test.txt 2>&1; TEST_RC=$?
# Parser is sourced from lib/tally.sh, never copied: the anchoring bug was fixed three times
# in this revision because each script carried its own copy.
source "$HERE/lib/tally.sh"
TALLY="$(tally_line /tmp/watch-test.txt)"
echo "test:  EXIT=$TEST_RC $TALLY"

PICKED="$(tally_field "$TALLY" picked)"; REFUSED="$(tally_field "$TALLY" refused)"
FAILEDN="$(tally_field "$TALLY" failed)"

if [ "${PICKED:-0}" -eq 0 ]; then
  echo
  echo "STOP: picked=0 — no test can fail, so no test can pass."
  echo "Not running the gate. Rejections named in /tmp/watch-check.txt:"
  grep '^\[load\] rejected' /tmp/watch-check.txt | sed -E 's/.*unbound_name: ([^ ]+).*\(([a-z_]+\.blood)\).*/  \1  \2/' | sort | uniq -c | sort -rn
  exit 2
fi
if [ "${REFUSED:-1}" -ne 0 ] || [ "${FAILEDN:-1}" -ne 0 ] || [ "$CHECK_RC" -ne 0 ]; then
  echo
  echo "STOP: check or test failed (refused=${REFUSED:-?} failed=${FAILEDN:-?} check=$CHECK_RC). Not running the gate."
  exit 3
fi

# ---------------------------------------------------------------- step 3
echo
if [ "${1:-}" != "--run-gate" ]; then
  echo "step 2 passed; gate not requested (pass --run-gate to run it)."
  exit 0
fi
echo "-- step 3: the seven-line gate --"
bash "$HERE/gate.sh"
