#!/usr/bin/env bash
# Deterministic checks: choreography, pause policy, saver timing, session marker, and the off-screen renders.
# Touches no Mac settings and opens no full-screen window.
set -euo pipefail
cd "$(dirname "$0")"
D=$(mktemp -d)
trap 'rm -rf "$D"' EXIT
swiftc -swift-version 5 Sources/Shared/Settings.swift Sources/Shared/Choreography.swift Sources/Shared/Policy.swift Tests/main.swift -o "$D/tests"
"$D/tests"
python3 Tests/spaces.py

./build.sh >/dev/null
S=build/still/look-still
$S --out "$D/still.png"
W=$(sips -g pixelWidth "$D/still.png" | awk '/pixelWidth/ {print $2}'); H=$(sips -g pixelHeight "$D/still.png" | awk '/pixelHeight/ {print $2}')
if [ "$W" = 3456 ] && [ "$H" = 2234 ]; then echo "ok   still is 3456 x 2234"; else echo "FAIL still size ${W}x${H}"; exit 1; fi
$S --out "$D/still-small.png" --size 864x558
$S --out "$D/open.png" --state open --size 864x558
if cmp -s "$D/still-small.png" "$D/open.png"; then echo "FAIL still equals open"; exit 1; else echo "ok   open differs from still"; fi
$S --out "$D/open0.png" --state open --at 0 --size 864x558
$S --out "$D/open10.png" --state open --at 10 --size 864x558
if cmp -s "$D/open0.png" "$D/open10.png"; then echo "FAIL --at does not set the open state's time"; exit 1; else echo "ok   --at sets the open state's time"; fi
# Brightest channel of the last saver frame is 0; the middle of the close is not black.
LAST=$($S --out "$D/black.png" --state sleep --at 1 --size 864x558 --stats)
case "$LAST" in max=0\ *) echo "ok   final saver frame is black";; *) echo "FAIL final frame not black: $LAST"; exit 1;; esac
MID=$($S --out "$D/mid.png" --state sleep --at 0.5 --size 864x558 --stats)
case "$MID" in max=0\ *) echo "FAIL mid-fade frame is black"; exit 1;; *) echo "ok   mid-fade frame still shows the gate";; esac
