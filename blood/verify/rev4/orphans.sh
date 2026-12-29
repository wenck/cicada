#!/bin/bash
# Orphan scan: `pub fn`s that production code never calls.
#
# The third blind spot, named by the supervisor: `blood check` reports unbound names and the
# dead-name scan starts from a name something references — so a function nobody calls is
# invisible to both. It compiles, it is tested, and it is dead. `restart_delay_ms` was found
# exactly this way, alive in logic.blood with 29 test references and zero production callers.
#
# How "called" is counted: occurrences of `<name>(` in production files, MINUS the one that is
# the declaration itself. A definition is `pub fn name(` so it contributes exactly 1; any call
# adds more. So `prod_calls = occurrences - 1`, and 0 means nobody calls it.
#
# A function reached only through a function pointer or a service provide block is not
# counted as called. That is deliberate: an indirect call is worth naming in the report, but
# the scan cannot see it, and pretending otherwise would make the scan unreliable in the
# direction that matters (calling a live function dead).
#
# Usage: verify/rev4/orphans.sh [project-dir]

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
PROJECT="${1:-$(cd "$HERE/../.." && pwd)}"
cd "$PROJECT" || exit 90

PROD="main.blood logic.blood record.blood export.blood native.blood"
TESTS="main_tests.blood logic_tests.blood record_tests.blood export_tests.blood"

rg --no-filename -o '^pub fn [a-z_][a-z0-9_]*' $PROD 2>/dev/null |
  sed 's/^pub fn //' | sort -u |
while read -r sym; do
  prod=$(rg --no-filename -o "\b${sym}\(" $PROD 2>/dev/null | wc -l | tr -d ' ')
  calls=$(( prod - 1 ))                      # minus the declaration
  [ "$calls" -gt 0 ] && continue
  tests=$(rg --no-filename -o "\b${sym}\(" $TESTS 2>/dev/null | wc -l | tr -d ' ')
  where=$(rg -l "\b${sym}\(" $PROD 2>/dev/null | tr '\n' ' ')
  printf 'ORPHAN  %-26s prod_calls=0  test_calls=%-3s defined_in=%s\n' "$sym" "$tests" "$where"
done
