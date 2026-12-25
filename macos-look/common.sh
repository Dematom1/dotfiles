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
SAVER_KEYS=(idleTime moduleDict CleanExit tokenRemovalAction showClock)
# Everything that identifies the wallpaper and screen saver choice, for before/after comparison.
settings_dump() {
  echo "== desktop pictures"; read_wallpaper
  echo "== wallpaper store (providers)"; plutil -p "$WALLPAPER_STORE" 2>/dev/null | grep -E 'Provider|"Type"' || true
  echo "== screensaver defaults"
  for k in "${SAVER_KEYS[@]}"; do
    echo "$k: $(defaults -currentHost read com.apple.screensaver $k 2>&1 | tr '\n' ' ')"
  done
}
# defaults words a missing key and a missing domain differently, deleting a domain's last key leaves an empty domain,
# and macOS 26 adds the time to the message, so every wording has to compare as unset. Only the saver lines are
# touched: a picture's path may hold the same words.
unset_alike() {
  local keys
  keys=$(IFS='|'; echo "${SAVER_KEYS[*]}")
  sed -E "s/^($keys): .*(Domain '.*' not found|Could not find key '.*' in domain '.*'|does not exist)\.? *$/\1: unset/"
}
# Swaps the wallpaper store while WallpaperAgent cannot touch it. The arguments are a command that takes the file to
# write as its last argument; it runs with the agent suspended, so it reads the newest store and no later choice is
# lost. The agent is then killed so launchd starts a fresh one that reads the new file.
replace_wallpaper_store() (
  # A suspended agent is never restarted by itself, so an interrupted run has to end it too.
  trap 'rm -f "$WALLPAPER_STORE.new"; killall -KILL WallpaperAgent 2>/dev/null || true' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
  killall -STOP WallpaperAgent 2>/dev/null || true
  "$@" "$WALLPAPER_STORE.new" && mv "$WALLPAPER_STORE.new" "$WALLPAPER_STORE"
)
