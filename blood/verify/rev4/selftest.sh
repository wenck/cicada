#!/bin/bash
# Self-test for dead_symbols.sh: proves it says NO on a clean tree and YES on a dirty one.
#
# A scanner that always fails is as useless as one that always passes, and this revision has
# already produced both shapes (a gate that printed GATE: FAIL and exited 0; a tally parser
# that would have accepted refused=1). So the scanner's two directions are fixtures, not
# claims.
#
# clean: prod.blood defines `size_of`; prod_tests.blood calls it and reads Widget.size.
# dirty: the same test file, with `size_of` deleted from prod.blood.
#
# Usage: verify/rev4/selftest.sh

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
SCAN="$HERE/dead_symbols.sh"
FAIL=0

echo "== clean fixture (expect EXIT=0) =="
bash "$SCAN" "$HERE/selftest-clean" > /tmp/ds-clean.$$ 2>&1
CLEAN_RC=$?
cat /tmp/ds-clean.$$
rm -f /tmp/ds-clean.$$
echo "clean EXIT=$CLEAN_RC"
[ "$CLEAN_RC" -eq 0 ] || { echo "SELFTEST FAIL: clean tree rejected"; FAIL=1; }

echo
echo "== dirty fixture (expect EXIT=1) =="
bash "$SCAN" "$HERE/selftest-dirty" > /tmp/ds-dirty.$$ 2>&1
DIRTY_RC=$?
cat /tmp/ds-dirty.$$
rm -f /tmp/ds-dirty.$$
echo "dirty EXIT=$DIRTY_RC"
[ "$DIRTY_RC" -ne 0 ] || { echo "SELFTEST FAIL: dirty tree accepted"; FAIL=1; }

# The dirty run must name the deleted function, not just fail for any reason.
bash "$SCAN" "$HERE/selftest-dirty" 2>&1 | grep -q 'size_of' \
  || { echo "SELFTEST FAIL: dirty run did not name size_of"; FAIL=1; }

echo
if [ "$FAIL" -eq 0 ]; then
  echo "SELFTEST PASS: scan exits 0 clean and 1 dirty, and names the dead symbol"
  exit 0
fi
echo "SELFTEST FAIL"
exit 1
