#!/bin/bash
# Rev-4 acceptance gate, written to the wording the implementer and supervisor agreed on.
#
#   check  : EXIT=0 AND first line is `ok: check` AND zero `rejected` lines
#   test   : picked > 0 AND refused == 0 AND failed == 0, with the total stated
#   build / bundle / codesign / plutil : EXIT=0 each, reported as five separate lines
#
# Nothing here is inferred from a pipeline: every exit code is captured from the command
# itself with a redirect, because `cmd | tail; echo $?` reports tail's status (a real
# mistake made twice in this project).
#
# Usage: verify/rev4/gate.sh [outdir]
# Exits 0 only when every gate passes.

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
# Derived, never hard-coded: this checkout is not always at one absolute path.
PROJECT="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$PROJECT/verify/rev4/gate-$(date +%Y%m%d-%H%M%S)}"
export PATH="$HOME/.blood/bin:$PATH"
mkdir -p "$OUT"
cd "$PROJECT" || exit 90

# The verdict list is the single source of truth. Status is DERIVED from the lines that are
# printed, not tracked alongside them: three separate status/output disagreements in this
# revision (a pipe, a `tail`, and `[ "" -gt 0 ]` falling through to exit 0) all came from
# computing the status somewhere other than where the message was produced. So the exit code
# is a count of FAIL lines in the same array that gets printed, and nothing else.
declare -a VERDICTS=()

say() { printf '%s\n' "$*"; }

verdict() { # name, ok(0/1), detail
  if [ "$2" -eq 0 ]; then
    VERDICTS+=("PASS  $1  $3")
  else
    VERDICTS+=("FAIL  $1  $3")
  fi
}

# ---------------------------------------------------------------- hash set first
{
  for f in main.blood main_tests.blood logic.blood logic_tests.blood record.blood \
           record_tests.blood native.blood native/asr.m native/audio.m native/mac_host.m \
           native/overlay.m native/record.m package.blood scripts/bundle.sh; do
    if [ -f "$f" ]; then
      printf '%s  %s  %s lines\n' "$(shasum -a 256 "$f" | cut -c1-8)" "$f" "$(wc -l < "$f" | tr -d ' ')"
    else
      printf 'MISSING  %s\n' "$f"
    fi
  done
  printf '%s  native/speech.m (must be absent)\n' \
    "$([ -f native/speech.m ] && shasum -a 256 native/speech.m | cut -c1-8 || echo ABSENT)"
} | tee "$OUT/hashes.txt"
say ""

# ---------------------------------------------------------------- check
blood check >"$OUT/check.txt" 2>&1; CHECK_RC=$?
CHECK_FIRST="$(head -1 "$OUT/check.txt")"
CHECK_REJ="$(grep -c '^\[load\] rejected' "$OUT/check.txt" || true)"
if [ "$CHECK_RC" -eq 0 ] && [ "$CHECK_FIRST" = "ok: check" ] && [ "$CHECK_REJ" -eq 0 ]; then
  verdict check 0 "exit=0 first='ok: check' rejected=0"
else
  verdict check 1 "exit=$CHECK_RC first='$CHECK_FIRST' rejected=$CHECK_REJ"
fi

# ---------------------------------------------------------------- test
BLOOD_NO_VERDICT_CACHE=1 blood test >"$OUT/test.txt" 2>&1; TEST_RC=$?
# Parser lives in verify/rev4/lib/tally.sh and is sourced, not copied: this same anchoring bug
# appeared in three scripts (quiet_gate.sh, watch.sh, here) and was fixed three times.
source "$HERE/lib/tally.sh"
TALLY="$(tally_line "$OUT/test.txt")"
PICKED="$(tally_field "$TALLY" picked)"; REFUSED="$(tally_field "$TALLY" refused)"
FAILEDN="$(tally_field "$TALLY" failed)"
if [ "$TEST_RC" -eq 0 ] && tally_ok "$TALLY"; then
  verdict test 0 "exit=0 $TALLY"
else
  verdict test 1 "exit=$TEST_RC $TALLY"
fi

# ---------------------------------------------------------------- build
# Built to an explicit path. A bare `blood build` writes ./app at the project root, so the
# no-Swift step below would inspect whatever binary an EARLIER bundle left at
# build/cicada-blood — a stale artefact certifying a tree it was not built from, which is the
# exact failure this gate exists to prevent. It surfaced on a fresh clone, where no earlier
# bundle had left one and the step failed outright.
blood build --dev -o "$PROJECT/build/cicada-blood" >"$OUT/build.txt" 2>&1; BUILD_RC=$?
verdict build "$([ "$BUILD_RC" -eq 0 ] && echo 0 || echo 1)" "exit=$BUILD_RC"

# ---------------------------------------------------------------- no Swift in the build
# The scope forbids Swift. `otool -L` shows direct links only, so a framework linked
# transitively is invisible there; undefined symbols are the stronger check. Run on the dev
# binary, which is the same code the bundle wraps.
if [ -f "$PROJECT/build/cicada-blood" ]; then
  nm -u "$PROJECT/build/cicada-blood" >"$OUT/nm-undefined.txt" 2>&1
  SWIFT_HITS="$(grep -c -E 'libswiftCore|SFSpeech' "$OUT/nm-undefined.txt" || true)"
  otool -L "$PROJECT/build/cicada-blood" >"$OUT/otool.txt" 2>&1
  DYLIB_HITS="$(grep -c -E 'libswift|Speech\.framework' "$OUT/otool.txt" || true)"
  if [ "${SWIFT_HITS:-0}" -eq 0 ] && [ "${DYLIB_HITS:-0}" -eq 0 ]; then
    verdict no-swift 0 "nm -u: 0 libswiftCore/SFSpeech; otool -L: 0 libswift/Speech.framework"
  else
    verdict no-swift 1 "nm -u hits=$SWIFT_HITS otool hits=$DYLIB_HITS"
  fi
else
  verdict no-swift 1 "no dev binary at build/cicada-blood"
fi

# ---------------------------------------------------------------- bundle
scripts/bundle.sh >"$OUT/bundle.txt" 2>&1; BUNDLE_RC=$?
verdict bundle "$([ "$BUNDLE_RC" -eq 0 ] && echo 0 || echo 1)" "exit=$BUNDLE_RC"

# ---------------------------------------------------------------- codesign
# A bundle left over from an earlier tree passes codesign and plutil happily, which would
# report a green signature over code nobody built in this run. So the bundle is only
# verified when build and bundle both succeeded in THIS run, and its mtime must be newer
# than the newest source file.
APP="$PROJECT/build/CicadaBlood.app"
NEWEST_SRC="$(find . -type f \( -name '*.blood' -o -name '*.m' \) -not -path './build/*' -not -path './verify/*' -print0 2>/dev/null | xargs -0 stat -f '%m %N' 2>/dev/null | sort -rn | head -1)"
BUNDLE_MTIME="$([ -d "$APP" ] && stat -f '%m' "$APP/Contents/MacOS/CicadaBlood" 2>/dev/null || echo 0)"
NEWEST_SRC_MTIME="${NEWEST_SRC%% *}"
FRESH="no"
if [ -n "${NEWEST_SRC_MTIME:-}" ] && [ "$BUNDLE_MTIME" -gt "$NEWEST_SRC_MTIME" ]; then FRESH="yes"; fi
if [ "$BUILD_RC" -ne 0 ] || [ "$BUNDLE_RC" -ne 0 ] || [ "$FRESH" != "yes" ]; then
  verdict codesign 1 "not verified: build=$BUILD_RC bundle=$BUNDLE_RC bundle_newer_than_sources=$FRESH"
  verdict plutil 1 "not verified: build=$BUILD_RC bundle=$BUNDLE_RC bundle_newer_than_sources=$FRESH"
elif [ -d "$APP" ]; then
  codesign --verify --deep --strict "$APP" >"$OUT/codesign.txt" 2>&1; CS_RC=$?
  codesign -d -r - "$APP" >"$OUT/designated.txt" 2>&1
  REQ_OK="no"
  grep -q 'identifier "com.wquguru.cicada.blood"' "$OUT/designated.txt" && REQ_OK="yes"
  if [ "$CS_RC" -eq 0 ] && [ "$REQ_OK" = "yes" ]; then
    verdict codesign 0 "exit=0 designated requirement names com.wquguru.cicada.blood"
  else
    verdict codesign 1 "exit=$CS_RC designated_ok=$REQ_OK"
  fi
  plutil -lint "$APP/Contents/Info.plist" >"$OUT/plutil.txt" 2>&1; PL_RC=$?
  verdict plutil "$([ "$PL_RC" -eq 0 ] && echo 0 || echo 1)" "exit=$PL_RC $(cat "$OUT/plutil.txt")"
else
  verdict codesign 1 "no bundle at $APP"
  verdict plutil 1 "no bundle at $APP"
fi

# ---------------------------------------------------------------- self
# The gate reports its own hash, so a report cannot be produced by an older gate than the one
# it describes. A tool that measures everything except itself is the same blind spot this
# revision keeps finding: the instrument and the subject must not be the same thing, but the
# instrument must also be able to name itself.
SELF_HASH="$(shasum -a 256 "$0" | cut -c1-8)"
verdict self 0 "gate.sh sha256=$SELF_HASH"

# ---------------------------------------------------------------- report
say ""
for v in "${VERDICTS[@]}"; do say "$v"; done
say ""
say "artifacts: $OUT"
# Status derived from the printed lines themselves: the same array, counted once.
FAILS=0
for v in "${VERDICTS[@]}"; do
  case "$v" in FAIL*) FAILS=$((FAILS + 1));; esac
done
if [ "$FAILS" -eq 0 ]; then say "GATE: PASS"; exit 0; fi
say "GATE: FAIL (${FAILS} of ${#VERDICTS[@]} gates)"
exit 1
