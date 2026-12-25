#!/usr/bin/env bash
# Removes the desktop agent, opening and saver; restores the wallpaper and screen saver recorded before install.
# The recording is deleted only after macOS reads back the same settings as before install.
set -uo pipefail
cd "$(dirname "$0")"
source ./common.sh

launchctl bootout "gui/$UIDN/$AGENT_LABEL" 2>/dev/null || true
rm -f "$AGENT_PLIST"
pkill -u "$UIDN" -f "MacOSLook/LookDesktop.app" 2>/dev/null || true
rm -rf "$SAVER"

cleanup_files() {
  rm -rf "$SUPPORT/session-marker" "$SUPPORT/gate-room-still-"*.png "$SUPPORT/LookDesktop.app" "$SUPPORT/agent.log"
}

if [ ! -f "$BACKUP/recorded" ]; then
  cleanup_files
  rmdir "$SUPPORT" 2>/dev/null || true
  echo "nothing recorded to restore; removed the look's files"
  exit 0
fi

rc=0
# Only an install sets moduleDict, so it is removed only when an install was recorded; a repeat run keeps
# the value the first run restored.
defaults -currentHost delete com.apple.screensaver moduleDict 2>/dev/null || true
if [ -f "$BACKUP/screensaver.plist" ]; then
  defaults -currentHost import com.apple.screensaver "$BACKUP/screensaver.plist" || rc=1
fi
if [ -f "$BACKUP/Index.plist" ]; then
  replace_wallpaper_store cp "$BACKUP/Index.plist" || rc=1
fi

# WallpaperAgent needs a moment to restart before the desktop picture can be read.
same=0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 2
  if [ "$(settings_dump | unset_alike)" = "$(unset_alike < "$BACKUP/settings-before.txt")" ]; then same=1; break; fi
done
if [ $rc -ne 0 ] || [ $same -ne 1 ]; then
  echo "could not confirm the earlier settings are back; the recording is kept in $BACKUP" >&2
  diff <(unset_alike < "$BACKUP/settings-before.txt") <(settings_dump | unset_alike) >&2 || true
  exit 1
fi
cleanup_files
rm -rf "$BACKUP"
rmdir "$SUPPORT" 2>/dev/null || true
echo "restored the earlier wallpaper and screen saver"
