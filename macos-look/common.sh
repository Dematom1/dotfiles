# Shared by install.sh and uninstall.sh.
SUPPORT="$HOME/Library/Application Support/MacOSLook"
BACKUP="$SUPPORT/backup"
AGENT_LABEL="local.macoslook.desktop"
AGENT_PLIST="$HOME/Library/LaunchAgents/$AGENT_LABEL.plist"
SAVER_DIR="$HOME/Library/Screen Savers"
SAVER="$SAVER_DIR/GateRoom.saver"
WALLPAPER_STORE="$HOME/Library/Application Support/com.apple.wallpaper/Store/Index.plist"
UIDN=$(id -u)

# One desktop picture path per line (the desktop image, per display).
read_wallpaper() {
  osascript -l JavaScript -e 'Application("System Events").desktops().map(function(d){return d.picture()}).join("\n")' 2>&1
}
# Everything that identifies the wallpaper and screen saver choice, for before/after comparison.
settings_dump() {
  echo "== desktop pictures"; read_wallpaper
  echo "== wallpaper store (providers)"; plutil -p "$WALLPAPER_STORE" 2>/dev/null | grep -E 'Provider|"Type"' || true
  echo "== screensaver defaults"
  for k in idleTime moduleDict CleanExit tokenRemovalAction showClock; do
    echo "$k: $(defaults -currentHost read com.apple.screensaver $k 2>&1 | tr '\n' ' ')"
  done
}
# defaults words a missing key and a missing domain differently, deleting a domain's last key leaves an empty domain,
# and macOS 26 adds the time to the message, so every wording has to compare as unset.
unset_alike() {
  sed -E "s/: .*(Domain '.*' not found|Could not find key '.*' in domain '.*'|does not exist)\.? *$/: unset/"
}
# Swaps the wallpaper store while WallpaperAgent cannot touch it: suspended during the copy, then killed so
# launchd starts a fresh one that reads the new file.
replace_wallpaper_store() {
  local rc=0
  killall -STOP WallpaperAgent 2>/dev/null || true
  # Guarded so set -e in the caller can never skip the kill below and leave the agent suspended.
  { cp "$1" "$WALLPAPER_STORE.new" && mv "$WALLPAPER_STORE.new" "$WALLPAPER_STORE"; } || rc=$?
  killall -KILL WallpaperAgent 2>/dev/null || true
  return $rc
}
