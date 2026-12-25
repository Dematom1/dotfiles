#!/usr/bin/env bash
# Everything that installs, registers or updates Infinitary through Homebrew.
# Kept out of the Brewfile: Bundle treats an app installed without a Homebrew
# receipt as missing and tries to install over it, which fails `just rebuild`.
#
#   setup-infinitary.sh                   register the installed copy, or install it on
#                                         a fresh Mac; never replaces a copy in use
#   setup-infinitary.sh status            print "<state> <installed> <offered> <app path>"
#   setup-infinitary.sh update [repair]   bring it to the cask's version, replacing the
#                                         copy in use; `repair` after a cut-off update.
#                                         `just update-casks` runs this outside the app
set -euo pipefail

marker="$HOME/Library/Application Support/infinitary/update-channel.json"

[[ $(uname -s) == Darwin ]] || { echo "Infinitary: macOS only"; exit 0; }
for dep in brew jq; do
  command -v "$dep" >/dev/null || { echo "missing base dep: $dep" >&2; exit 1; }
done

# Keep the channel the app already uses; a fresh Mac gets stable.
cask=infinitary-labs/tap/infinitary
if [[ -r $marker ]] && grep -q '"channel" *: *"alpha"' "$marker"; then
  cask=infinitary-labs/tap/infinitary@alpha
fi

# Sorts a pre-release before its release: 0.8.22-alpha.3 is older than 0.8.22.
older() {
  local tilde='~'  # a bare ~ in the replacement would expand to $HOME
  local a=${1/-/$tilde} b=${2/-/$tilde}
  [[ $a != "$b" && $(printf '%s\n%s\n' "$a" "$b" | /usr/bin/sort -V | head -1) == "$a" ]]
}

# recorded: the version Homebrew has on record, empty when it has none. The
# app's own version is read apart from it: a cut-off or refused install can
# leave a record without the app, or the app without a record.
read_state() {
  local info
  info=$(brew info --cask --json=v2 "$cask" </dev/null) || { echo "Homebrew cannot read $cask" >&2; return 1; }
  offered=$(jq -r '.casks[0].version' <<<"$info")
  recorded=$(jq -r '.casks[0].installed // ""' <<<"$info")
  app=$(jq -r 'first(.casks[0].artifacts[] | select(has("app")) | .target)' <<<"$info")
  installed=""
  if [[ -d $app ]]; then
    installed=$(/usr/bin/plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist" 2>/dev/null) \
      || installed=unknown
  fi

  if [[ -z $installed ]]; then
    state=absent
  elif [[ -n $recorded ]]; then
    state=current
    if [[ $recorded != "$offered" ]] || older "$installed" "$offered"; then state=outdated; fi
  elif [[ $(/usr/bin/xattr -p com.getinfinitary.installation "$app/Contents/Info.plist" 2>/dev/null) == 1:homebrew:* ]]; then
    state=unrecorded
  else
    state=direct
  fi
}

update() {
  local repair=${1:-} brew_status=0 how=""
  case $state in
    absent) if [[ -n $recorded ]]; then how=reinstall; else how=force; fi ;;
    current) [[ -z $repair ]] || how=reinstall ;;
    # Homebrew upgrades only from an older record: with the record already at
    # the cask's version it reports nothing to do, whatever the app is.
    outdated) if [[ -n $repair || $recorded == "$offered" ]]; then how=reinstall; else how=upgrade; fi ;;
    unrecorded)
      if [[ -n $repair ]] || older "$installed" "$offered"; then
        how=force
      elif [[ $installed == "$offered" ]]; then
        how=adopt
      else
        echo "Infinitary $installed is newer than the cask's $offered; left as it is" >&2
        return 1
      fi
      ;;
    direct)
      echo "Infinitary $installed was not installed by Homebrew and updates itself; left as it is"
      return 0
      ;;
  esac
  case $how in
    "") echo "Infinitary $installed is up to date"; return 0 ;;
    upgrade) brew upgrade --cask "$cask" </dev/null || brew_status=$? ;;
    reinstall) brew reinstall --cask --force "$cask" </dev/null || brew_status=$? ;;
    force) brew install --cask --force "$cask" </dev/null || brew_status=$? ;;
    adopt) brew install --cask --adopt "$cask" </dev/null || brew_status=$? ;;
  esac

  # When Homebrew quits the app, the background run ends cleanly and launchd
  # leaves it down. Without -k this starts nothing that already runs.
  if [[ $how != adopt ]]; then
    launchctl kickstart "gui/$(id -u)/com.getinfinitary.infinitary.run" >/dev/null 2>&1 \
      || echo "Open Infinitary to carry on with its tasks: its background run could not be started"
  fi

  read_state || return 1
  if [[ $brew_status -eq 0 && $state == current ]]; then
    echo "Infinitary $installed is installed and on Homebrew's record"
    return 0
  fi
  echo "Infinitary was not updated cleanly (brew exited $brew_status): the app is ${installed:-missing}, Homebrew's record is ${recorded:-missing}, the cask offers $offered" >&2
  return 1
}

read_state

case ${1:-} in
  status) echo "$state ${installed:--} $offered $app"; exit 0 ;;
  update) update "${2:-}"; exit ;;
  "") ;;
  *) echo "usage: setup-infinitary.sh [status | update [repair]]" >&2; exit 2 ;;
esac

if [[ -n $recorded ]]; then
  echo "Infinitary is already managed by Homebrew ($cask); update with: just update-casks --with-infinitary"
  exit 0
fi

if [[ $state == absent ]]; then
  brew install --cask "$cask"
  exit 0
fi

# --adopt takes over the existing app only when its version matches the cask
# exactly, and otherwise errors without touching it. Never fall back to a plain
# install, which would replace a running app.
echo "==> Adopting the installed Infinitary into Homebrew ($cask)"
if ! brew install --cask --adopt "$cask"; then
  cat >&2 <<MSG
Homebrew could not adopt Infinitary $installed.
It only adopts a copy whose version equals the cask's ($offered). To replace the
copy in use, which pauses its tasks while it restarts, run:
  just update-casks --with-infinitary
MSG
  exit 1
fi
