#!/usr/bin/env bash
# Removes the desktop agent, opening and saver; restores the wallpaper and screen saver recorded before install.
set -uo pipefail
cd "$(dirname "$0")"
source ./common.sh

launchctl bootout "gui/$UIDN/$AGENT_LABEL" 2>/dev/null || true
rm -f "$AGENT_PLIST"
pkill -u "$UIDN" -f "MacOSLook/LookDesktop.app" 2>/dev/null || true
rm -rf "$SAVER"

if [ -f "$BACKUP/recorded" ]; then
  [ -f "$BACKUP/screensaver.plist" ] && defaults -currentHost import com.apple.screensaver "$BACKUP/screensaver.plist"
  if [ -f "$BACKUP/Index.plist" ]; then
    killall WallpaperAgent 2>/dev/null || true
    sleep 1
    cp "$BACKUP/Index.plist" "$WALLPAPER_STORE"
    restart_wallpaper_agent
  fi
  rm -rf "$BACKUP" "$SUPPORT/session-marker" "$SUPPORT/gate-room-still.png" "$SUPPORT/LookDesktop.app" "$SUPPORT/agent.log"
  rmdir "$SUPPORT" 2>/dev/null || true
  echo "restored the earlier wallpaper and screen saver"
else
  rm -rf "$SUPPORT/session-marker" "$SUPPORT/LookDesktop.app" "$SUPPORT/agent.log" "$SUPPORT/gate-room-still.png"
  rmdir "$SUPPORT" 2>/dev/null || true
  echo "nothing recorded to restore; removed the look's files"
fi
