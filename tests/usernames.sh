#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# Each nix eval of a system repeats most of its module evaluation, so one eval
# per profile returns every fact the assertions below read. Homes and Home
# Manager settings are keyed by account, so a wrong username reads as null and
# reaches its own assertion instead of stopping the eval.
read_profile() {
  nix eval --json "$repo#darwinConfigurations.$1.config" --apply 'config: {
    primaryUser = config.system.primaryUser;
    homes = builtins.mapAttrs (_: user: user.home) config.users.users;
    casks = map (cask: cask.name) config.homebrew.casks;
    homeManager = builtins.mapAttrs (_: user: {
      inherit (user.home) homeDirectory sessionPath;
      sessionVariables = {
        inherit (user.home.sessionVariables)
          CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS
          CHROME_DEVTOOLS_AXI_MCP_PATH
          CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH;
      };
      aliasNames = builtins.attrNames user.programs.zsh.shellAliases;
    }) config.home-manager.users;
  }' > "$tmp/$1.json" || fail "$1 profile did not evaluate"
}

fact() {
  jq -r "$1" "$tmp/$profile.json"
}

user_fact() {
  jq -r --arg user "$user" ".homeManager[\$user] | $1" "$tmp/$profile.json"
}

for profile_user in personal:laszlohoranszky work:laszlo; do
  IFS=: read -r profile user <<<"$profile_user"
  read_profile "$profile"

  [[ $(fact .primaryUser) == "$user" ]] \
    || fail "$profile profile selected the wrong primary user"
  [[ $(fact '.homes | keys | join(",")') == "$user" ]] \
    || fail "$profile profile rendered an unexpected user set"
  [[ $(fact '.homes[]') == "/Users/$user" ]] \
    || fail "$profile profile selected the wrong home"
  [[ $(user_fact .homeDirectory) == "/Users/$user" ]] \
    || fail "$profile Home Manager selected the wrong home"
  if [[ $profile == personal ]]; then
    [[ $(user_fact '.sessionPath[0]') == /opt/homebrew/bin ]] \
      || fail "darwin session PATH does not put Homebrew ahead of /usr/bin"
  fi

  [[ $(user_fact '.sessionVariables.CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS') == 1 ]] \
    || fail "$profile profile did not disable chrome-devtools-mcp usage statistics"
  launcher=$(user_fact '.sessionVariables.CHROME_DEVTOOLS_AXI_MCP_PATH')
  [[ $launcher == /nix/store/*/bin/chrome-devtools-mcp ]] \
    || fail "$profile profile did not select the Nix-managed chrome-devtools-mcp launcher"
  [[ $launcher != *"/Users/"*"/Code/dotfiles"* ]] \
    || fail "$profile profile browser launcher depends on a source checkout path"
  [[ $(user_fact '.sessionVariables.CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH') == "/Users/$user/.cache/puppeteer/chrome/current/"*"/Google Chrome for Testing" ]] \
    || fail "$profile profile does not launch Chrome for Testing through the current link"
  casks=$(fact '.casks | join(",")')
  [[ $casks != *automic-vault* ]] \
    || fail "$profile profile still installs Automic Vault"
  alias_names=$(user_fact '.aliasNames | join(",")')
  if grep -Eqi 'TOKEN|SECRET|PASSWORD|PASS|API_KEY|ACCESS_KEY|PRIVATE_KEY|AUTH' <<<"$alias_names"; then
    fail "$profile profile renders a shell alias that looks like a secret assignment"
  fi
  [[ -x $launcher ]] || fail "$profile profile browser launcher is not executable"
  node --check "$launcher" >/dev/null \
    || fail "$profile profile browser launcher is not a Node-compatible JavaScript entrypoint"
done

fake_bin="$tmp/bin"
mkdir -p "$fake_bin"
cat > "$fake_bin/nix" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == eval && "$2" == --raw ]] || exit 90
printf '%s\n' "$3" >> "$TEST_NIX_LOG"
case "$3" in
  *'#darwinConfigurations.personal.config.system.primaryUser') printf '%s' laszlohoranszky ;;
  *'#darwinConfigurations.work.config.system.primaryUser') printf '%s' laszlo ;;
  *) exit 91 ;;
esac
EOF
cat > "$fake_bin/id" <<'EOF'
#!/usr/bin/env bash
[[ "$*" == -un ]] || exit 92
printf '%s\n' "$TEST_CURRENT_USER"
EOF
cat > "$fake_bin/sudo" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" > "$TEST_SUDO_LOG"
EOF
chmod +x "$fake_bin/nix" "$fake_bin/id" "$fake_bin/sudo"

run_rebuild() {
  local current_user=$1
  local profile=${2-__missing__}
  local case_name=$3
  local home="$tmp/home-$case_name"
  mkdir -p "$home/.config"
  if [[ "$profile" != __missing__ ]]; then
    printf '%s\n' "$profile" > "$home/.config/dotfiles-profile"
  fi
  : > "$tmp/nix-$case_name.log"
  rm -f "$tmp/sudo-$case_name.log"
  HOME="$home" \
    TEST_CURRENT_USER="$current_user" \
    TEST_NIX_LOG="$tmp/nix-$case_name.log" \
    TEST_SUDO_LOG="$tmp/sudo-$case_name.log" \
    PATH="$fake_bin:/usr/bin:/bin" \
    "$repo/rebuild.sh"
}

run_rebuild laszlohoranszky __missing__ personal-default
[[ $(<"$tmp/sudo-personal-default.log") == "darwin-rebuild switch --flake $tmp/home-personal-default/Code/dotfiles#personal" ]] \
  || fail "default personal rebuild selected the wrong flake"

run_rebuild laszlo work work
[[ $(<"$tmp/sudo-work.log") == "darwin-rebuild switch --flake $tmp/home-work/Code/dotfiles#work" ]] \
  || fail "work rebuild selected the wrong flake"

set +e
output=$(run_rebuild laszlo __missing__ missing-on-work 2>&1)
status=$?
set -e
[[ $status -eq 1 ]] || fail "missing work profile returned $status instead of 1"
[[ $output == *"profile 'personal' targets macOS account 'laszlohoranszky'"* ]] \
  || fail "missing work profile did not explain the account mismatch"
[[ ! -e "$tmp/sudo-missing-on-work.log" ]] || fail "missing work profile reached darwin-rebuild"

set +e
output=$(run_rebuild laszlohoranszky work wrong-account 2>&1)
status=$?
set -e
[[ $status -eq 1 ]] || fail "wrong-account work profile returned $status instead of 1"
[[ $output == *"profile 'work' targets macOS account 'laszlo'"* ]] \
  || fail "wrong-account work profile did not explain the account mismatch"
[[ ! -e "$tmp/sudo-wrong-account.log" ]] || fail "wrong-account work profile reached darwin-rebuild"

for unsupported in staging ''; do
  case_name=unsupported-${unsupported:-empty}
  set +e
  output=$(run_rebuild laszlo "$unsupported" "$case_name" 2>&1)
  status=$?
  set -e
  [[ $status -eq 1 ]] || fail "unsupported profile '$unsupported' returned $status instead of 1"
  [[ $output == *"Unsupported dotfiles profile"* ]] || fail "unsupported profile '$unsupported' had no clear error"
  [[ ! -s "$tmp/nix-$case_name.log" ]] || fail "unsupported profile '$unsupported' reached Nix evaluation"
  [[ ! -e "$tmp/sudo-$case_name.log" ]] || fail "unsupported profile '$unsupported' reached darwin-rebuild"
done

echo "username regressions OK"
