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
  osascript -l JavaScript -e 'Application("System Events").desktops().map(function(d){return d.picture()}).join("\n")'
}
# Everything that identifies the wallpaper and screen saver choice, for before/after comparison.
settings_dump() {
  echo "== desktop pictures"; read_wallpaper
  echo "== wallpaper store (providers)"; plutil -p "$WALLPAPER_STORE" 2>/dev/null | grep -E 'Provider|"Type"' || true
  echo "== screensaver defaults"; defaults -currentHost read com.apple.screensaver 2>&1 || true
}
restart_wallpaper_agent() { killall WallpaperAgent 2>/dev/null || true; sleep 2; }
