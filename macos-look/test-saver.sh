#!/usr/bin/env bash
# Loads the built saver in a 480x300 window. $1 = seconds before the fade begins (default 2),
# the saver closes over saverFade_s from a test copy of settings. Verifies it quits on willstop.
set -euo pipefail
cd "$(dirname "$0")"
[ -d build/GateRoom.saver ] || ./build.sh
D=$(mktemp -d)
cp -R build/GateRoom.saver "$D/GateRoom.saver"
R="$D/GateRoom.saver/Contents/Resources"
echo '{"saverFade_s": 4}' > "$R/settings.json"
echo "{\"displaySleepAC_s\": 0, \"displaySleepBattery_s\": 0, \"saverIdle_s\": 0, \"testFadeStart_s\": ${1:-2}}" > "$R/timing.json"
codesign --force --sign - "$D/GateRoom.saver" 2>/dev/null
swiftc -swift-version 5 Tests/saver-host.swift -o "$D/host"
set +e
"$D/host" "$D/GateRoom.saver" 8
code=$?
set -e
rm -rf "$D"
if [ $code -eq 4 ]; then echo "FAIL: saver never drew"; exit 1; fi
if [ $code -eq 3 ]; then echo "FAIL: host survived willstop"; exit 1; fi
echo "host exited with code $code after willstop"
