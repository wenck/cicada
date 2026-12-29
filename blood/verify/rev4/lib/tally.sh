# The one tally parser. Source this; never copy it.
#
# Why this file exists: the same anchoring bug appeared in three scripts in one revision
# (`quiet_gate.sh`, `watch.sh`, `gate.sh`). Each time the pattern was written from memory of a
# FAILING run — `grep -E '^listed=…'` — which never matches a PASSING run, because `blood test`
# prints `ok listed=0 picked=… passed=…` on success and `listed=0 …` only when it refuses.
# Each copy reported `picked=0` on a tree whose tests had all passed, and each was fixed
# separately. A comment saying "the original fix lives here" does not stop a fourth copy; one
# sourced file does.
#
# Contract: source this, call `tally_field <tally> <field>`. `tally_get <file>` prints the tally
# line from a captured test log (empty when there is none).
#
# The anchor is `(^| )` on purpose. Do not "simplify" it to `^`.

# tally_line <file> — the tally line from a captured `blood test` output, or empty.
tally_line() {
  grep -E '(^| )listed=[0-9]+ picked=[0-9]+ executed=[0-9]+ passed=[0-9]+ failed=[0-9]+' "$1" 2>/dev/null |
    tail -1
}

# tally_field <tally> <field> — one field's value, or empty when absent.
tally_field() {
  printf '%s' "${1:-}" | sed -n "s/.*[ ]${2}=\([0-9]*\).*/\1/p"
}

# tally_ok <tally> <expected_passed> — 0 when the tally describes a clean run of that size.
# Requires picked > 0 (a suite that loaded), refused == 0 (not a subset or a dead workspace),
# failed == 0, and passed == the expected count. The expected count is passed in because a
# count that silently drops is the signature of tests that stopped loading.
tally_ok() {
  local t="${1:-}" want="${2:-}"
  local picked refused failed passed
  picked=$(tally_field "$t" picked)
  refused=$(tally_field "$t" refused)
  failed=$(tally_field "$t" failed)
  passed=$(tally_field "$t" passed)
  [ -n "$picked" ] || return 1
  [ "$picked" -gt 0 ] || return 1
  [ "${refused:-1}" -eq 0 ] || return 1
  [ "${failed:-1}" -eq 0 ] || return 1
  if [ -n "$want" ]; then [ "${passed:-0}" -eq "$want" ] || return 1; fi
  return 0
}
