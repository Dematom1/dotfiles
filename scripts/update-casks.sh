#!/usr/bin/env bash
# Update installed Homebrew casks. Usage: just update-casks [--with-infinitary | --status]
#
# The work runs as a one-shot launchd job, never in the calling shell: a coding
# agent's shell lives inside Infinitary, whose background process stops its
# tasks once the app is replaced, which would cut Homebrew off halfway. The job
# therefore runs from copies of these scripts in $state and keeps nothing open
# in the checkout, which may be a worktree that goes away.
#
# The log is the record of a run: a "started" line with no "finished" line after
# it, and no job running, is a run that was cut off. $state/in-progress holds
# one file per cask whose update began and did not end well; the next run
# repairs those first, because Homebrew's own record can already name the new
# version while the app is missing.
set -euo pipefail

label=dotfiles.update-casks
state="$HOME/.local/state/update-casks"
log="$HOME/Library/Logs/update-casks.log"
target="gui/$(id -u)/$label"
mark="==> update-casks"

usage() { echo "usage: just update-casks [--with-infinitary | --status]" >&2; exit 2; }

running() { launchctl print "$target" 2>/dev/null | grep -q '^[[:space:]]*state = running'; }

# The newest run's lines, from its "started" line on.
last_run() {
  [[ -f $log ]] || return 0
  awk -v start="$mark started" 'index($0, start) == 1 { run = "" } { run = run $0 "\n" } END { printf "%s", run }' "$log"
}

# Exit status: 0 finished with everything updated, 1 failed or cut off, 2 still running.
verdict() {
  local last
  if running; then echo "update-casks is still running; log: $log"; return 2; fi
  last=$(last_run | grep -F "$mark" | tail -1) || true
  case $last in
    "$mark finished: ok"*) echo "The last run finished. Log: $log" ;;
    "$mark finished: "*) echo "The last run finished with failures. Log: $log" >&2; return 1 ;;
    "$mark started"*) echo "The last run was cut off before it finished; it is safe to run again. Log: $log" >&2; return 1 ;;
    *) echo "update-casks has not run yet" ;;
  esac
}

# ---------------------------------------------------------------- the job ---

failures=()
fail() { echo "FAILED $*"; failures+=("$1"); }

cask_info() { brew info --cask --json=v2 "$1" </dev/null; }

# Homebrew replaces an app and then changes its files' group. Where macOS refuses
# that last step, Homebrew drops its record and leaves the new app behind, so try
# a write first, as Homebrew does, while nothing has been touched.
can_change() {
  local app=$1 error
  [[ -d $app ]] || return 0
  if error=$({ : >"$app/.homebrew-write-test"; } 2>&1); then
    rm -f "$app/.homebrew-write-test"
    return 0
  fi
  echo "$error"
  echo "Left $app untouched: this job may not change it. If macOS refused, allow bash under System Settings > Privacy & Security > App Management, then run this again."
  return 1
}

can_change_all() {
  local app
  while IFS= read -r app; do can_change "$app" || return 1; done \
    < <(jq -r '.casks[0].artifacts[] | select(has("app")) | .target' <<<"$1")
}

# update_cask TOKEN BREW-ARGS...
update_cask() {
  local token=$1 info recorded offered status=0
  shift
  echo "--- $token"
  info=$(cask_info "$token") || { fail "$token" "(Homebrew cannot read this cask)"; return 0; }
  can_change_all "$info" || { fail "$token" "(not allowed to change the app)"; return 0; }
  : >"$state/in-progress/$token"
  brew "$@" "$token" </dev/null || status=$?
  info=$(cask_info "$token") || info='{"casks":[{}]}'
  recorded=$(jq -r '.casks[0].installed // ""' <<<"$info")
  offered=$(jq -r '.casks[0].version // ""' <<<"$info")
  # Without a record Homebrew forgets the cask, so keep it for the next run.
  [[ -z $recorded ]] || rm -f "$state/in-progress/$token"
  if [[ $status -eq 0 && -n $recorded && $recorded == "$offered" ]]; then
    echo "updated $token to $recorded"
  else
    fail "$token" "(brew exited $status; Homebrew's record is ${recorded:-missing}, the cask offers ${offered:-unknown})"
  fi
}

infinitary_waits=""

update_infinitary() {
  local allowed=$1 repair="" line status installed offered app
  # A Mac that never had Infinitary lacks its tap, so there is nothing to read.
  [[ $allowed == yes || $(brew tap </dev/null) == *infinitary-labs/tap* ]] || return 0
  [[ ! -e $state/in-progress/infinitary ]] || repair=repair
  line=$(/bin/bash "$state/setup-infinitary.sh" status) || { fail infinitary "(its state could not be read)"; return 0; }
  read -r status installed offered app <<<"$line"
  if [[ -z $repair ]]; then
    case $status in
      absent | current) return 0 ;;
      direct) echo "Infinitary $installed was not installed by Homebrew and updates itself"; return 0 ;;
    esac
  fi
  if [[ $allowed != yes ]]; then
    infinitary_waits=" - Infinitary not updated, it needs a yes"
    echo "NOT UPDATED infinitary: installed $installed, offered $offered${repair:+, and its last update was cut off}."
    [[ $status != unrecorded ]] || echo "Homebrew has no record of this copy."
    echo "Updating it pauses every task until it restarts. Get a yes first, then run: just update-casks --with-infinitary"
    return 0
  fi
  echo "--- infinitary"
  can_change "$app" || { fail infinitary "(not allowed to change the app)"; return 0; }
  : >"$state/in-progress/infinitary"
  if ! /bin/bash "$state/setup-infinitary.sh" update $repair; then
    fail infinitary "(see above)"
    # With the app gone and no record, only this file tells the next run to put it back.
    [[ -d $app ]] || return 0
  fi
  rm -f "$state/in-progress/infinitary"
}

# macOS refuses this job's write to each of these apps, and the program it holds
# responsible could not be confirmed, so they are left to update themselves or
# by hand. Postico updates itself; AgentsView and Pi Launcher ship no updater.
left_to_own_updater() {
  case $1 in
    agentsview | pi-launcher | postico) return 0 ;;
  esac
  return 1
}

run_job() {
  local allowed=$1 outdated token
  echo "$mark started $(date '+%F %T')"
  # Update metadata once, here. The long cleanup period keeps Homebrew's own
  # cleanup to the cask just updated: its periodic one also removes old formulae.
  export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_ASK=1 \
    HOMEBREW_CLEANUP_PERIODIC_FULL_DAYS=36500
  brew update </dev/null || fail "brew update"

  for token in "$state"/in-progress/*; do
    token=${token##*/}
    [[ $token != '*' && $token != infinitary ]] || continue
    echo "$token: its last update did not finish; installing it again"
    update_cask "$token" reinstall --cask --force
  done

  if outdated=$(brew outdated --cask --json=v2 </dev/null) \
    && outdated=$(jq -r '.casks[] | select(.pinned | not) | .name' <<<"$outdated"); then
    while IFS= read -r token; do
      [[ -n $token && ! $token =~ ^infinitary(@|$) ]] || continue
      if left_to_own_updater "$token"; then echo "--- $token: left to its own updater"; continue; fi
      update_cask "$token" upgrade --cask
    done <<<"$outdated"
  else
    fail "brew outdated"
  fi

  # Last, because its restart pauses whoever is waiting for this run.
  update_infinitary "$allowed"

  if [[ ${#failures[@]} -eq 0 ]]; then
    echo "$mark finished: ok$infinitary_waits $(date '+%F %T')"
  else
    echo "$mark finished: failed: $(IFS=,; echo "${failures[*]}") $(date '+%F %T')"
    return 1
  fi
}

# ----------------------------------------------------------- the launcher ---

# Runs under lockf, so two callers cannot both find no job and replace each other's.
submit() {
  local allowed=$1 scripts plist="$state/job.plist"
  if running; then return 3; fi
  scripts=$(cd "$(dirname "$0")" && pwd)
  cp "$scripts/update-casks.sh" "$scripts/setup-infinitary.sh" "$state/"
  # /bin/bash, not the caller's: macOS remembers its App Management permission
  # by program, and a Nix store path changes with every update.
  jq -n --arg label "$label" --arg script "$state/update-casks.sh" --arg allowed "$allowed" --arg log "$log" \
    --arg home "$HOME" --arg path "$(dirname "$(command -v brew)"):/usr/bin:/bin:/usr/sbin:/sbin:$(dirname "$(command -v jq)")" '{
      Label: $label,
      ProgramArguments: ["/bin/bash", $script, "--job", $allowed],
      EnvironmentVariables: { PATH: $path },
      WorkingDirectory: $home,
      RunAtLoad: true,
      StandardOutPath: $log,
      StandardErrorPath: $log
    }' | plutil -convert xml1 -o "$plist" -
  # A finished job stays loaded until the next run.
  if launchctl print "$target" >/dev/null 2>&1; then launchctl bootout "$target"; fi
  launchctl bootstrap "${target%/*}" "$plist"
}

launch() {
  local allowed=$1 shown size status=0 waited=0 begun="" ended=""
  mkdir -p "$state/in-progress" "$(dirname "$log")"
  touch "$log"
  shown=$(wc -c <"$log")
  /usr/bin/lockf -k -s -t 30 "$state/lock" "$BASH" "$0" --submit "$allowed" || status=$?
  case $status in
    0) echo "Running as launchd job $label. It carries on if this shell ends; read the result with: just update-casks --status" ;;
    3)
      echo "update-casks is already running, so this call starts nothing and shows that run." >&2
      [[ $allowed != yes ]] || echo "Run it again afterwards to update Infinitary." >&2
      begun=yes
      ;;
    *) echo "launchd did not start the job" >&2; return 1 ;;
  esac
  # Copy the log here in steps rather than with tail -f, which would outlive a killed shell.
  while :; do
    # Read before the log, so the last pass prints what the job wrote before it ended.
    if running; then begun=yes; elif [[ -n $begun || $waited -ge 10 ]]; then ended=yes; fi
    size=$(wc -c <"$log")
    if [[ $size -gt $shown ]]; then
      tail -c "+$((shown + 1))" "$log" | head -c "$((size - shown))"
      shown=$size
      begun=yes
    fi
    [[ -z $ended ]] || break
    [[ -n $begun ]] || waited=$((waited + 1))
    sleep 1
  done
  verdict
}

[[ $(uname -s) == Darwin ]] || { echo "update-casks: macOS only"; exit 0; }
for dep in brew jq launchctl; do
  command -v "$dep" >/dev/null || { echo "missing base dep: $dep" >&2; exit 1; }
done

case ${1:-} in
  --job) run_job "$2"; exit ;;
  --submit) submit "$2"; exit ;;
  --status) [[ $# -eq 1 ]] || usage; last_run; verdict; exit ;;
  --with-infinitary) [[ $# -eq 1 ]] || usage; allowed=yes ;;
  "")
    allowed=no
    if [[ -t 0 && -t 1 ]]; then
      read -r -p "Update Infinitary too, if it needs it? Every task pauses until it restarts. [y/N] " answer
      [[ ! $answer =~ ^[Yy] ]] || allowed=yes
    fi
    ;;
  *) usage ;;
esac
launch "$allowed"
