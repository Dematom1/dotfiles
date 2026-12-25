#!/usr/bin/env bash
# Builds and installs the Gate Room look for this user: wallpaper still, screen saver, login opening and live
# desktop agent. Only this user's account changes. Undo with ./uninstall.sh.
set -euo pipefail
cd "$(dirname "$0")"
source ./common.sh

# Always rebuild so an edited settings.json or shader is what gets installed.
./build.sh

mkdir -p "$SUPPORT" "$BACKUP" "$SAVER_DIR" "$HOME/Library/LaunchAgents"

# Record the earlier look once, so a second install never overwrites it.
if [ ! -f "$BACKUP/recorded" ]; then
  settings_dump > "$BACKUP/settings-before.txt"
  if [ -f "$WALLPAPER_STORE" ]; then cp "$WALLPAPER_STORE" "$BACKUP/Index.plist"; fi
  # An absent domain has nothing to back up; an existing one must export, or the original cannot be restored.
  if defaults -currentHost read com.apple.screensaver >/dev/null 2>&1; then
    if ! defaults -currentHost export com.apple.screensaver "$BACKUP/screensaver.plist" 2>/dev/null || [ ! -s "$BACKUP/screensaver.plist" ]; then
      rm -f "$BACKUP/screensaver.plist" "$BACKUP/settings-before.txt" "$BACKUP/Index.plist"
      echo "could not back up the screen saver settings; nothing was changed" >&2
      exit 1
    fi
  fi
  date -u +%FT%TZ > "$BACKUP/recorded"
  echo "recorded earlier wallpaper and screen saver in $BACKUP"
fi

# Settle any earlier install before replacing it.
launchctl bootout "gui/$UIDN/$AGENT_LABEL" 2>/dev/null || true

# Still wallpaper at the built-in display's native size; the lock and FileVault screens copy it.
# The name carries a hash so macOS reloads the picture when the look changes.
TMP_STILL=$(mktemp -t gate-still).png
build/still/look-still --out "$TMP_STILL" --size 3456x2234
STILL="$SUPPORT/gate-room-still-$(shasum "$TMP_STILL" | cut -c1-8).png"
rm -f "$SUPPORT"/gate-room-still-*.png
mv "$TMP_STILL" "$STILL"

# Desktop app
launchctl bootout "gui/$UIDN/$AGENT_LABEL" 2>/dev/null || true
rm -rf "$SUPPORT/LookDesktop.app"; cp -R build/LookDesktop.app "$SUPPORT/LookDesktop.app"
codesign --force --sign - "$SUPPORT/LookDesktop.app"

# Screen saver, with the display-off timing it needs to reach black on time.
# pmset lists "Battery Power:" and "AC Power:" sections; take displaysleep (minutes) from the named one.
disp() { pmset -g custom | awk -v sec="$1" '/Power:/ {f = index($0, sec) > 0} f && /displaysleep/ {print $2 * 60; exit}'; }
AC=$(disp "AC Power"); BATT=$(disp "Battery Power")
rm -rf "$SAVER"; cp -R build/GateRoom.saver "$SAVER"
cat > "$SAVER/Contents/Resources/timing.json" <<J
{"displaySleepAC_s": ${AC:-0}, "displaySleepBattery_s": ${BATT:-0}}
J
codesign --force --sign - "$SAVER"

# Wallpaper. The screen saver choice cannot be written from a script: macOS 14 and later keep it in the
# wallpaper store, whose entry for a third-party saver is not documented and is reset to the default when it
# does not decode. So the saver is installed and the user picks it once in System Settings.
osascript -e "tell application \"System Events\" to tell every desktop to set picture to POSIX file \"$STILL\""
# That reaches only the Space in front on each display, so copy the entry macOS wrote for it to every other Space.
# The agent writes that entry a moment later and must not be stopped before it has.
SPREAD=(python3 ./wallpaper-spaces.py set "$WALLPAPER_STORE" "$STILL")
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  if "${SPREAD[@]}" /dev/null 2>/dev/null; then break; fi
done
SPREAD_ERROR=
if ! SAID=$(replace_wallpaper_store "${SPREAD[@]}" 2>&1); then SPREAD_ERROR=${SAID:-could not write the wallpaper store}; fi
# Older macOS reads the saver from this key.
defaults -currentHost write com.apple.screensaver moduleDict -dict moduleName GateRoom path "$SAVER" type -int 0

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

# Read back what macOS holds, so a silent miss is reported.
ok=1
[ -z "$SPREAD_ERROR" ] || { echo "WARNING: the still was not copied to every Space: $SPREAD_ERROR" >&2; ok=0; }
# The restarted WallpaperAgent answers only once it has read the store. Checked after that, the store shows what
# macOS kept, because an entry it cannot read is reset.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  FRONT=$(read_wallpaper) || true
  if [ "$(sort -u <<<"$FRONT")" = "$STILL" ]; then break; fi
done
sleep 3
[ "$(sort -u <<<"$FRONT")" = "$STILL" ] || { echo "WARNING: desktop picture is not the Gate Room still" >&2; ok=0; }
if ! MISSED=$(python3 ./wallpaper-spaces.py check "$WALLPAPER_STORE" "$STILL" 2>&1); then
  echo "WARNING: these places do not have the Gate Room still:" >&2
  echo "  ${MISSED//$'\n'/$'\n'  }" >&2
  ok=0
fi
[ -f "$SAVER/Contents/Resources/timing.json" ] || { echo "WARNING: saver has no timing.json" >&2; ok=0; }
launchctl print "gui/$UIDN/$AGENT_LABEL" >/dev/null 2>&1 || { echo "WARNING: desktop agent is not loaded" >&2; ok=0; }

cat <<M
Installed. The desktop agent starts at each login and the Gate Room saver is in ~/Library/Screen Savers.
Two settings are yours, because macOS has no script for them:
  1. System Settings, Screen Saver: pick Gate Room.
  2. System Settings, Wallpaper, Clock Appearance (or Lock Screen): pick a thin sans-serif weight.
Undo everything: macos-look/uninstall.sh
M
[ $ok = 1 ] || exit 1
