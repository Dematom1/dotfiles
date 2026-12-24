#!/usr/bin/env bash
# Builds and installs the Gate Room look for this user: wallpaper still, screen saver, live desktop agent.
# Only this user's account changes. Undo with ./uninstall.sh.
set -euo pipefail
cd "$(dirname "$0")"
source ./common.sh

[ -x build/still/look-still ] && [ -d build/LookDesktop.app ] && [ -d build/GateRoom.saver ] || ./build.sh

mkdir -p "$SUPPORT" "$BACKUP" "$SAVER_DIR" "$HOME/Library/LaunchAgents"

# Record the earlier look once, so a second install never overwrites it.
if [ ! -f "$BACKUP/recorded" ]; then
  settings_dump > "$BACKUP/settings-before.txt"
  [ -f "$WALLPAPER_STORE" ] && cp "$WALLPAPER_STORE" "$BACKUP/Index.plist"
  defaults -currentHost export com.apple.screensaver "$BACKUP/screensaver.plist" 2>/dev/null || true
  date -u +%FT%TZ > "$BACKUP/recorded"
  echo "recorded earlier wallpaper and screen saver in $BACKUP"
fi

# Settle any earlier install before replacing it.
launchctl bootout "gui/$UIDN/$AGENT_LABEL" 2>/dev/null || true

# Still wallpaper at the built-in display's native size; the lock and FileVault screens copy it.
STILL="$SUPPORT/gate-room-still.png"
build/still/look-still --out "$STILL" --size 3456x2234

# Desktop app
rm -rf "$SUPPORT/LookDesktop.app"; cp -R build/LookDesktop.app "$SUPPORT/LookDesktop.app"
codesign --force --sign - "$SUPPORT/LookDesktop.app"

# Screen saver, with the display-off timing it needs to reach black on time.
disp() { pmset -g custom | awk -v sec="$1" '$0 ~ sec {f=1} f && /displaysleep/ {print $2*60; exit}'; }
AC=$(disp "AC Power"); BATT=$(disp "Battery Power")
IDLE=$(defaults -currentHost read com.apple.screensaver idleTime 2>/dev/null || echo 0)
rm -rf "$SAVER"; cp -R build/GateRoom.saver "$SAVER"
cat > "$SAVER/Contents/Resources/timing.json" <<J
{"displaySleepAC_s": ${AC:-0}, "displaySleepBattery_s": ${BATT:-0}, "saverIdle_s": ${IDLE:-0}}
J
codesign --force --sign - "$SAVER"
defaults -currentHost write com.apple.screensaver moduleDict -dict moduleName GateRoom path "$SAVER" type -int 0

# Wallpaper
osascript -e "tell application \"System Events\" to tell every desktop to set picture to POSIX file \"$STILL\""

# Login agent
cat > "$AGENT_PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$AGENT_LABEL</string>
<key>ProgramArguments</key><array><string>$SUPPORT/LookDesktop.app/Contents/MacOS/LookDesktop</string></array>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
<key>LimitLoadToSessionType</key><string>Aqua</string>
<key>ProcessType</key><string>Interactive</string>
<key>StandardErrorPath</key><string>$SUPPORT/agent.log</string>
</dict></plist>
P
launchctl bootstrap "gui/$UIDN" "$AGENT_PLIST"

cat <<M
Installed. The desktop agent starts at each login; the saver is Gate Room.
One setting is yours: macOS has no script for the lock screen clock font. Open System Settings,
Wallpaper, Clock Appearance (or Lock Screen) and pick a thin sans-serif weight.
Undo everything: macos-look/uninstall.sh
M
