#!/usr/bin/env bash
# Deterministic checks: choreography, pause policy, saver timing, session marker, and the off-screen renders.
# Touches no Mac settings and opens no full-screen window.
set -euo pipefail
cd "$(dirname "$0")"
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
swiftc -swift-version 5 Sources/Shared/Settings.swift Sources/Shared/Choreography.swift Sources/Shared/Policy.swift Tests/main.swift -o "$D/tests"
"$D/tests"

./build.sh >/dev/null 2>&1
S=build/still/look-still
$S --out "$D/still.png"
W=$(sips -g pixelWidth "$D/still.png" | awk '/pixelWidth/ {print $2}'); H=$(sips -g pixelHeight "$D/still.png" | awk '/pixelHeight/ {print $2}')
[ "$W" = 3456 ] && [ "$H" = 2234 ] && echo "ok   still is 3456 x 2234" || { echo "FAIL still size ${W}x${H}"; exit 1; }
$S --out "$D/open.png" --state open --size 864x558
$S --out "$D/black.png" --state sleep --at 1 --size 864x558
$S --out "$D/still-small.png" --size 864x558
# The still, the open state and the closed-to-black frame must differ; the last must be black.
cmp -s "$D/still-small.png" "$D/open.png" && { echo "FAIL still equals open"; exit 1; } || echo "ok   open differs from still"
# Brightest channel of the last saver frame is 0.
$S --out "$D/black.png" --state sleep --at 1 --size 864x558 --stats | grep -q '^max=0 ' && echo "ok   final saver frame is black" || { echo "FAIL final frame not black"; exit 1; }
$S --out "$D/mid.png" --state sleep --at 0.5 --size 864x558 --stats | grep -q '^max=0 ' && { echo "FAIL mid-fade frame is black"; exit 1; } || echo "ok   mid-fade frame still shows the gate"
