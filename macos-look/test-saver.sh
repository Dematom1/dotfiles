#!/usr/bin/env bash
# Loads the freshly built saver in a 480x300 window (never full screen). The saver closes after $1 seconds
# (default 2) over a 4 s fade from a test copy of its settings. Passes only if the saver drew frames and its
# host exited by itself, with status 0, after com.apple.screensaver.willstop.
set -euo pipefail
cd "$(dirname "$0")"
./build.sh >/dev/null 2>&1
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
cp -R build/GateRoom.saver "$D/GateRoom.saver"
R="$D/GateRoom.saver/Contents/Resources"
echo '{"saverFade_s": 4}' > "$R/settings.json"
echo "{\"displaySleepAC_s\": 0, \"displaySleepBattery_s\": 0, \"testFadeStart_s\": ${1:-2}}" > "$R/timing.json"
codesign --force --sign - "$D/GateRoom.saver" 2>/dev/null
swiftc -swift-version 5 Tests/saver-host.swift -o "$D/host"
code=0
"$D/host" "$D/GateRoom.saver" 8 > "$D/out.txt" 2>&1 || code=$?
cat "$D/out.txt"
if [ "$code" -ne 0 ]; then echo "FAIL: saver host exit status $code (0 = quit on willstop)"; exit 1; fi
grep -q "frames drawn" "$D/out.txt" && grep -q "posting willstop" "$D/out.txt" || { echo "FAIL: host did not complete"; exit 1; }
echo "ok   saver drew and its host quit after willstop"
