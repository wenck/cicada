#!/bin/bash
# Quiet-gate control: proves the signal gate stays shut on the quiet path, and that the
# assertion can fail.
#
# Why: main.blood:2578 passed a literal `true` into segment_closed, so the guard inside
# `if !has_signal { return false }` never ran in production. The fix passes the real flag and
# drops the outer `&&`. The risk is that the merge turns a *bypassed* gate into an *open* one —
# in which case a quiet room submits on the first 700 ms pause, which is exactly the rev-3 bug
# this project already spent a revision fixing.
#
# So this runs three assertions against the project's current logic.blood, copied into a
# scratch project so nothing here can affect the real build:
#   quiet at the cap      -> must be false
#   quiet at the cap, with signal -> must be true (else the cap is simply disabled)
#   quiet long pause, no signal   -> must be false
#
# And then it proves the assertions can fail: it removes the guard, expects two failures, and
# restores the file byte-for-byte, checking the hash comes back.
#
# Usage: verify/rev4/quiet_gate.sh

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# Derived, never hard-coded: this checkout is not always at one absolute path.
PROJECT="$(cd "$HERE/../.." && pwd)"
SCRATCH="$HERE/quiet-gate"
export PATH="$HOME/.blood/bin:$PATH"
cd "$SCRATCH" || exit 90

FAIL=0
say() { printf '%s\n' "$*"; }

# ---- 1. fresh copy of the real logic.blood
cp "$PROJECT/logic.blood" ./logic.blood
BEFORE="$(shasum -a 256 logic.blood | cut -c1-8)"
say "logic.blood copied: sha256=$BEFORE"

# ---- 2. the three assertions
BLOOD_NO_VERDICT_CACHE=1 blood test >/tmp/qg-ok.txt 2>&1; RC=$?
# Sourced, not copied. This script's own history is why: it first anchored at `^listed=`, then
# matched a literal substring, and each fix was local. lib/tally.sh now owns both the anchor and
# the field-by-field comparison.
source "$HERE/lib/tally.sh"
TALLY="$(tally_line /tmp/qg-ok.txt)"
say "assertions: EXIT=$RC $TALLY"
if [ "$RC" -ne 0 ] || ! tally_ok "$TALLY" 3; then
  say "FAIL: the quiet-gate assertions did not all pass on the current logic.blood"
  grep 'fail cases' /tmp/qg-ok.txt | head -5
  FAIL=1
fi

# ---- 3. prove the assertions can fail: remove the guard
perl -pi -e 's/    if !has_signal \{ return false \}/    \/\/ guard removed: the open-gate mutant/' logic.blood
MUT="$(shasum -a 256 logic.blood | cut -c1-8)"
if [ "$MUT" = "$BEFORE" ]; then
  say "FAIL: mutation did not change the file (guard text not found?)"
  FAIL=1
else
  say "mutant applied: sha256=$MUT"
  BLOOD_NO_VERDICT_CACHE=1 blood test >/tmp/qg-mut.txt 2>&1; MRC=$?
  MUT_TALLY="$(tally_line /tmp/qg-mut.txt)"
  say "mutant: EXIT=$MRC $MUT_TALLY"
  # The mutant must fail. Using tally_ok with no expected count would accept a passing run, so
  # the condition is stated directly: a killed mutant means failed > 0.
  if [ "$MRC" -eq 0 ] || [ "$(tally_field "$MUT_TALLY" failed)" = "0" ]; then
    say "FAIL: the open-gate mutant survived — the assertions cannot detect it"
    FAIL=1
  else
    say "mutant killed, failing assertions:"
    grep 'fail cases' /tmp/qg-mut.txt | head -5
  fi
fi

# ---- 4. restore and prove the restore
cp "$PROJECT/logic.blood" ./logic.blood
AFTER="$(shasum -a 256 logic.blood | cut -c1-8)"
say "restored: sha256=$AFTER"
if [ "$AFTER" != "$BEFORE" ]; then
  say "FAIL: restore did not return the original bytes"
  FAIL=1
fi

say ""
if [ "$FAIL" -eq 0 ]; then
  say "QUIET-GATE: PASS (shut on quiet, shut on the mutant, restored to $BEFORE)"
  exit 0
fi
say "QUIET-GATE: FAIL"
exit 1
