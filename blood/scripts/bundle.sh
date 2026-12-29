#!/usr/bin/env bash
# Builds build/CicadaBlood.app (release) or build/dev/CicadaBlood.app (dev): compiles
# `app.main`, cuts AppIcon.icns from assets/icon.png, copies the local ASR daemon into
# Resources, writes Info.plist (menu-bar app, system-audio and microphone usage strings)
# and signs it.
#
#   scripts/bundle.sh [release|dev]
#
# Dev builds use their own bundle id, name and output path, so their permissions and log
# never mix with the release app's, and a dev run can never leave the release path signed
# under the dev identity.
#
# Bundle layout and ad-hoc signing with a fixed designated requirement follow
# Bloodcast (scripts/bundle.sh, © Tyler Reiff, used with permission).
set -euo pipefail
trap 'echo "error: ${BASH_SOURCE[0]##*/} line $LINENO: \"$BASH_COMMAND\" exited $?" >&2' ERR

cd "$(dirname "$0")/.."
export PATH="$HOME/.blood/bin:$PATH"

# `blood build` with no -o writes ./app at the project root; drop one left by a bare run.
if [[ -f app ]]; then
  rm -f app
  echo "note: removed stale ./app left by a bare 'blood build'"
fi

profile="${1:-release}"
if [[ "$profile" != "release" && "$profile" != "dev" ]]; then
  echo "usage: scripts/bundle.sh [release|dev]" >&2
  exit 2
fi

# Single source of truth for CFBundleShortVersionString.
[[ -f VERSION ]] || { echo "error: VERSION is missing at the project root (expected e.g. 0.1.0)" >&2; exit 1; }
version="$(tr -d '[:space:]' < VERSION)"
[[ -n "$version" ]] || { echo "error: VERSION is empty; it must hold a version such as 0.1.0" >&2; exit 1; }

# Keep the SDK paired with the active Xcode linker when the standalone CLT is newer.
if [[ -z "${SDKROOT:-}" ]]; then
  SDKROOT="$(xcrun --sdk macosx --show-sdk-path)"
  export SDKROOT
fi

[[ -f assets/icon.png ]] || { echo "error: assets/icon.png is missing (generate it with assets/make_icon.m)" >&2; exit 1; }

mkdir -p build
bin_out="build/cicada-blood"
if [[ "$profile" == "release" ]]; then
  blood build --release -o "$bin_out"
else
  blood build --dev -o "$bin_out"
fi

bundle_id="com.wquguru.cicada.blood"
name="知了"
app="build/CicadaBlood.app"
if [[ "$profile" != "release" ]]; then
  bundle_id="com.wquguru.cicada.blood.dev"
  name="知了 Dev"
  app="build/dev/CicadaBlood.app"
fi

rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$bin_out" "$app/Contents/MacOS/CicadaBlood"
chmod +x "$app/Contents/MacOS/CicadaBlood"

# Every standard macOS icon size, cut from the 1024 px source.
icon_tmp="$(mktemp -d)"
trap 'rm -rf "$icon_tmp"' EXIT
iconset="$icon_tmp/AppIcon.iconset"
mkdir -p "$iconset"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" assets/icon.png --out "$iconset/icon_${size}x${size}.png" >/dev/null
  sips -z "$((size * 2))" "$((size * 2))" assets/icon.png --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$app/Contents/Resources/AppIcon.icns"

# The local Qwen3-ASR daemon, vendored at `daemon/` so the build never depends on an
# external checkout: local_asr_service.py beside its `asr_service/` package, so the
# script's own sys.path insert finds the package. Copied, never symlinked: a link breaks
# the moment the source moves. The app derives this path from its own executable,
# `Contents/MacOS/CicadaBlood` -> `Contents/Resources/asr_service/local_asr_service.py`.
asr_src="daemon"
asr_dst="$app/Contents/Resources/asr_service"
for needed in "$asr_src/local_asr_service.py" "$asr_src/asr_service"; do
  [[ -e "$needed" ]] || { echo "error: the vendored ASR daemon source $needed is missing; the app would launch nothing and fail at runtime" >&2; exit 1; }
done
[[ -f "$asr_src/asr_service/__init__.py" ]] || { echo "error: $asr_src/asr_service has no __init__.py; that is not the package the daemon imports" >&2; exit 1; }
# A rebuild must never mix the previous copy's modules with this one's.
rm -rf "$asr_dst"
mkdir -p "$asr_dst"
cp "$asr_src/local_asr_service.py" "$asr_dst/local_asr_service.py"
cp -R "$asr_src/asr_service" "$asr_dst/asr_service"
# The source checkout's bytecode is for its own Python, and a stale .pyc can shadow a
# module that this copy replaced.
find "$asr_dst" -name __pycache__ -type d -prune -exec rm -rf {} +
find "$asr_dst" -name '*.pyc' -delete
[[ -f "$asr_dst/asr_service/app.py" ]] || { echo "error: $asr_dst/asr_service/app.py is missing after the copy; the daemon would start and fail to import its HTTP surface" >&2; exit 1; }

plist="$app/Contents/Info.plist"
cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleIdentifier</key><string>$bundle_id</string>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleDisplayName</key><string>$name</string>
  <key>CFBundleExecutable</key><string>CicadaBlood</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>LSUIElement</key><true/>
  <key>LSMultipleInstancesProhibited</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAudioCaptureUsageDescription</key><string>知了 reads the system audio you choose to listen to, so it can show live text. Speech is transcribed on this Mac by a local model.</string>
  <key>NSMicrophoneUsageDescription</key><string>This prototype listens to system audio only; it does not use the microphone.</string>
  <key>NSHumanReadableCopyright</key><string>Copyright © 2026 知了 Cicada</string>
</dict>
</plist>
PLIST

plutil -lint "$plist" >/dev/null || { echo "error: $plist is not a valid plist" >&2; exit 1; }

# A fixed designated requirement (the bundle id alone) so rebuilding keeps the system-audio
# and microphone grants instead of asking again after every build.
codesign --force --sign - --requirements "=designated => identifier \"$bundle_id\"" "$app" >/dev/null
codesign --verify --deep --strict "$app"
echo "$app"
