#!/bin/bash
# Runs the unit tests. With only the Command Line Tools, Swift Testing lives outside the default search paths.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 scripts/check-agents.py
if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found: install uv (https://docs.astral.sh/uv/) to run the Python daemon unit tests" >&2
    exit 1
fi
# The daemon's unit tests need numpy/fastapi/httpx, which bare python3 lacks here.
# No --offline: a cold cache on a fresh CI runner must be able to download.
# The modules are named, not discovered: `-k 'not test_process'` silently matched nothing, and
# naming them also keeps test_process.py (real daemon, real weights, ~1 min) out of the fast loop.
# It runs as its own step below.
uv run --with httpx --with fastapi --with python-multipart --with soundfile --with numpy \
    python3 -m unittest tools.test_vocabulary tools.test_model_files tools.test_model_manager tools.test_app
if [[ "${CICADA_SKIP_PROCESS_TESTS:-}" != 1 ]]; then
    # The real-process suite: starts the daemon as a child, asserts over HTTP, checks it exits.
    # Skipped only where no model weights exist (a fresh CI image without ~/.cache/asr_models).
    if [[ -d "$HOME/.cache/asr_models/qwen3-asr-0.6b-4bit" ]]; then
        uv run --with httpx --with fastapi --with python-multipart --with soundfile --with numpy \
            python3 -m unittest tools.test_process
    else
        echo "no local ASR model in ~/.cache/asr_models: skipping the real-process daemon tests"
    fi
fi
D=${DEVELOPER_DIR:-$(xcode-select -p)}
F=$D/Library/Developer/Frameworks
L=$D/Library/Developer/usr/lib
extra=()
P=$(dirname "$(xcrun --find swiftc)")/../lib/swift/host/plugins/testing
if [[ -f "$P/libTestingMacros.dylib" && -f "$F/_Testing_Foundation.framework/_Testing_Foundation" && ! -d "$F/_Testing_Foundation.framework/Modules" ]]; then
    # Some CLT releases ship the overlay binary but not its Swift module.
    extra+=(--disable-xctest -Xswiftc -Xfrontend -Xswiftc -disable-cross-import-overlays -Xswiftc -plugin-path -Xswiftc "$P")
fi
exec swift test -Xswiftc -F -Xswiftc "$F" -Xlinker -F -Xlinker "$F" -Xlinker -rpath -Xlinker "$F" -Xlinker -rpath -Xlinker "$L" ${extra[@]+"${extra[@]}"} "$@"
