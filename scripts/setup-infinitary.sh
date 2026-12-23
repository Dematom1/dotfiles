#!/usr/bin/env bash
# Register Infinitary with Homebrew without ever replacing a copy that is in use.
# Kept out of the Brewfile: Bundle treats an app installed without a Homebrew
# receipt as missing and tries to install over it, which fails `just rebuild`.
set -euo pipefail

app=/Applications/Infinitary.app
marker="$HOME/Library/Application Support/infinitary/update-channel.json"

[[ $(uname -s) == Darwin ]] || { echo "Infinitary: macOS only"; exit 0; }
command -v brew >/dev/null || { echo "missing base dep: brew" >&2; exit 1; }

# Keep the channel the app already uses; a fresh Mac gets stable.
cask=infinitary-labs/tap/infinitary
if [[ -r $marker ]] && grep -q '"channel" *: *"alpha"' "$marker"; then
  cask=infinitary-labs/tap/infinitary@alpha
fi

if brew list --cask --versions "$cask" >/dev/null 2>&1; then
  echo "Infinitary is already managed by Homebrew ($cask); update with: brew upgrade --cask $cask"
  exit 0
fi

if [[ ! -d $app ]]; then
  brew install --cask "$cask"
  exit 0
fi

# --adopt takes over the existing app only when its version matches the cask
# exactly, and otherwise errors without touching it. Never fall back to a plain
# install, which would replace a running app.
echo "==> Adopting the installed Infinitary into Homebrew ($cask)"
if ! brew install --cask --adopt "$cask"; then
  installed=$(defaults read "$app/Contents/Info" CFBundleShortVersionString 2>/dev/null || echo unknown)
  cat >&2 <<MSG
Homebrew could not adopt Infinitary $installed, and the app was left untouched.
It only adopts a copy whose version equals the cask's ($(brew info --cask "$cask" --json=v2 | jq -r '.casks[0].version')).
Update Infinitary to that version, then run this again, or quit it and run:
  brew install --cask --force $cask
MSG
  exit 1
fi
