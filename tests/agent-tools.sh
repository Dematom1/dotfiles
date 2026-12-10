#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

jq -e '((.mcp // {}) | has("memtrace") | not)' \
  "$repo/opencode/opencode.json" >/dev/null \
  || fail "OpenCode configuration still registers a removed agent integration"

bash "$repo/tests/claude-native-install.sh"

system=$(nix eval --impure --raw --expr 'builtins.currentSystem')
bash_bin=$(command -v bash)
case "$system" in
  aarch64-darwin)
    # The installer is Darwin-only (home.nix gates it); it relies on BSD mv -h.
    bash "$repo/tests/chrome-for-testing.sh"
    targets=(
      'personal:darwinConfigurations.personal.config.home-manager.users.laszlohoranszky'
      'work:darwinConfigurations.work.config.home-manager.users.laszlo'
    )
    ;;
  x86_64-linux|aarch64-linux)
    targets=("sandbox:homeConfigurations.\"captain@$system\".config")
    ;;
  *) fail "unsupported test host system '$system'" ;;
esac

# Renovate bumps packages/npm/<name>, so expected versions come from its lockfile.
locked_version() {
  jq -er --arg dependency "$2" '.packages["node_modules/" + $dependency].version' \
    "$repo/packages/npm/$1/package-lock.json"
}
m87_version=$(locked_version m87 @kunchenguid/m87)

nix build --no-link "$repo#checks.$system.agent-tools-layout"
m87_package=$(nix build --no-link --print-out-paths "$repo#m87")
backpass_package=$(nix build --no-link --print-out-paths "$repo#backpass")
acpx_package=$(nix build --no-link --print-out-paths "$repo#acpx")
node -e 'const p = require(process.argv[1]); if (p.name !== "@kunchenguid/m87" || p.version !== process.argv[2] || p.repository.url !== "git+https://github.com/kunchenguid/m87.git") process.exit(1)' \
  "$m87_package/libexec/m87/node_modules/@kunchenguid/m87/package.json" "$m87_version" \
  || fail "M87 package identity does not match the authoritative upstream"
node -e 'const p = require(process.argv[1]); if (p.name !== "backpass" || p.version !== process.argv[2] || p.bin.backpass !== "./bin/backpass.js") process.exit(1)' \
  "$backpass_package/libexec/backpass/node_modules/backpass/package.json" "$(locked_version backpass backpass)" \
  || fail "backpass package identity does not match the authoritative upstream"
node -e 'const p = require(process.argv[1]); if (p.name !== "acpx" || p.version !== process.argv[2] || p.bin.acpx !== "dist/cli.js") process.exit(1)' \
  "$acpx_package/libexec/acpx/node_modules/acpx/package.json" "$(locked_version acpx acpx)" \
  || fail "acpx package identity does not match the authoritative upstream"

for target in "${targets[@]}"; do
  IFS=: read -r profile prefix <<<"$target"

  packages=$(nix eval --raw "$repo#$prefix.home.packages" \
    --apply 'pkgs: builtins.concatStringsSep "," (map (pkg: pkg.pname or "") pkgs)')
  [[ ",$packages," == *,m87,* ]] || fail "$profile profile does not install M87"
  [[ ",$packages," == *,backpass,* ]] || fail "$profile profile does not install backpass"
  [[ ",$packages," == *,acpx,* ]] || fail "$profile profile does not install acpx"
  if [[ "$system" == aarch64-darwin ]]; then
    # A cask's zap stanza trashed native Claude Code once; cleanup must never zap.
    [[ $(nix eval --raw "$repo#darwinConfigurations.$profile.config.homebrew.onActivation.cleanup") != zap ]] \
      || fail "$profile Homebrew cleanup zaps removed casks"
    # Activation's own PATH has no curl; the install step must bring its tools.
    claude_install=$(nix eval --raw "$repo#$prefix.home.activation.claudeNativeInstall.data")
    install_path=$(sed -n 's/^ *PATH="\([^"]*\)".*/\1/p' <<<"$claude_install")
    [[ $(env -i PATH="$install_path" "$bash_bin" --norc -c 'command -v curl') == /nix/store/*/bin/curl ]] \
      || fail "$profile Claude install step does not run Nix's curl"
    env -i PATH="$install_path" "$bash_bin" --norc -c 'command -v shasum sysctl uname' >/dev/null \
      || fail "$profile Claude install step lacks the installer's macOS tools"
    [[ ",$packages," != *,tailscale,* ]] || fail "$profile still installs nixpkgs tailscale on darwin"
    tailscale_wrapper=$(nix build --no-link --print-out-paths "$repo#$prefix.home.file.\".local/bin/tailscale\".source")
    bash "$repo/tests/tailscale-app-cli.sh" "$tailscale_wrapper"
  else
    [[ ",$packages," == *,tailscale,* ]] || fail "$profile no longer installs nixpkgs tailscale"
  fi

  home_path=$(nix build --no-link --print-out-paths "$repo#$prefix.home.path")
  [[ -x "$home_path/bin/m87" ]] || fail "$profile Home Manager path has no M87 executable"
  [[ $("$home_path/bin/m87" --version) == "$m87_version" ]] \
    || fail "$profile M87 executable has the wrong version"
  # Every AXI tool the justfile sets hooks up for, or keeps hook-free, is Nix-installed.
  hook_commands=$(just --justfile "$repo/justfile" --evaluate axi-tools)
  if [[ "$profile" == work ]]; then
    hook_commands+=" $(just --justfile "$repo/justfile" --evaluate axi-tools-work)"
  fi
  axi_commands="$hook_commands $(just --justfile "$repo/justfile" --evaluate axi-tools-no-hooks)"
  for command in backpass acpx treehouse $axi_commands; do
    [[ -x "$home_path/bin/$command" ]] || fail "$profile Home Manager path has no $command executable"
    [[ $(PATH="$home_path/bin" command -v "$command") == "$home_path/bin/$command" ]] \
      || fail "$profile Home Manager path does not resolve $command"
  done
  # hey-axi wraps Basecamp's HEY CLI; a `hey` that is the rakyll load tester
  # (nixpkgs' or an old `go install`) answers its JSON calls with usage text.
  [[ $(PATH="$home_path/bin" command -v hey) == "$home_path/bin/hey" ]] \
    || fail "$profile Home Manager path does not resolve hey"
  [[ $(HOME=/nonexistent "$home_path/bin/hey" --version) == "hey version "* ]] \
    || fail "$profile hey is not Basecamp's HEY CLI"
  # A hook-list tool without `setup hooks` warns on every rebuild; list it in
  # axi-tools-no-hooks instead.
  for command in $hook_commands; do
    "$home_path/bin/$command" setup --help 2>&1 | grep -Eq '(^|[^[:alnum:]_-])setup[[:space:]]+hooks([^[:alnum:]_-]|$)' \
      || fail "$profile $command has no 'setup hooks'; move it to axi-tools-no-hooks"
  done

  pi_fff=$(nix eval --raw "$repo#$prefix.home.file.\".pi/agent/extensions/pi-fff\".source")
  [[ -f "$pi_fff/index.ts" ]] || fail "$profile Pi extension path has no pi-fff entrypoint"
  node -e 'const p = require(process.argv[1]); if (p.name !== "@ff-labs/pi-fff" || p.version !== process.argv[2] || p.pi.extensions[0] !== "./src/index.ts") process.exit(1)' \
    "$(dirname "$pi_fff")/package.json" "$(locked_version pi-fff @ff-labs/pi-fff)" \
    || fail "$profile Pi extension path has the wrong package identity"

  agent_tooling=$(nix eval --raw "$repo#$prefix.home.activation.agentTooling.data")

  activation_file=$(mktemp "$repo/.agent-activation-shell.XXXXXX")
  printf '%s\n' "$agent_tooling" > "$activation_file"
  activation_status=0
  bash "$repo/tests/agent-tooling-activation.sh" "$profile" "$activation_file" || activation_status=$?
  rm -f "$activation_file"
  ((activation_status == 0)) || exit "$activation_status"

  models_source=$(nix build --no-link --print-out-paths "$repo#$prefix.home.file.\".pi/agent/models.json\".source")
  [[ -L "$models_source" && "$(readlink "$models_source")" == */pi/models.json ]] \
    || fail "$profile Pi models catalog is not sourced from the repository"
  jq -e '.providers["opencode-go"].apiKey == "$OPENCODE_API_KEY"' "$repo/pi/models.json" >/dev/null \
    || fail "$profile Pi models catalog lost its non-secret credential reference"

  [[ $(nix eval --json "$repo#$prefix.home.file" \
    --apply 'files: builtins.hasAttr ".claude/skills" files') == true ]] \
    || fail "$profile does not expose the generated Claude skill root"

  m87_config=$(nix eval --raw "$repo#$prefix.home.activation.m87GithubDiscovery.data")
  activation_file=$(mktemp "$repo/.m87-activation-shell.XXXXXX")
  printf '%s\n' "$m87_config" > "$activation_file"
  python3 "$repo/tests/m87-discovery.py" "$m87_package" "$activation_file"
  rm -f "$activation_file"
done

m87_sandbox=$(mktemp -d "$repo/.agent-tools-m87.XXXXXX")
awkless_sandbox=$(mktemp -d "$repo/.agent-tools-m87-awkless.XXXXXX")
skills_sandbox=$(mktemp -d "$repo/.agent-tools-skills.XXXXXX")
trap 'rm -rf "$m87_sandbox" "$awkless_sandbox" "$skills_sandbox"' EXIT
M87_STATE_DIR="$m87_sandbox/state" "$m87_package/bin/m87" \
  init --yes --plugin skip --no-install-service >/dev/null
DRY_RUN_CMD='' M87_STATE_DIR="$m87_sandbox/state" HOME="$m87_sandbox/home" \
  bash -euo pipefail -c "$m87_config"
M87_STATE_DIR="$m87_sandbox/state" "$m87_package/bin/m87" plugin list \
  | awk '
      /^installed:/ { in_installed = 1; next }
      /^[^[:space:]]/ { in_installed = 0 }
      in_installed && /^[[:space:]]*-[[:space:]]+id:[[:space:]]+github[[:space:]]*$/ { found = 1 }
      END { exit !found }
    ' \
  || fail "M87 activation did not add the missing bundled GitHub plugin"

M87_STATE_DIR="$awkless_sandbox/state" "$m87_package/bin/m87" \
  init --yes --plugin skip --no-install-service >/dev/null
set +e
awkless_output=$(env -i HOME="$awkless_sandbox/home" USER=agent \
  PATH="$m87_package/bin" M87_STATE_DIR="$awkless_sandbox/state" DRY_RUN_CMD='' \
  "$bash_bin" -euo pipefail -c "$m87_config" 2>&1)
awkless_status=$?
set -e
[[ $awkless_status -eq 0 ]] || fail "M87 activation failed without PATH awk: $awkless_output"
[[ "$awkless_output" != *EPIPE* ]] || fail "M87 activation still emitted a downstream EPIPE"

failure_m87="$m87_sandbox/failing-m87"
cat > "$failure_m87" <<'EOF'
#!/usr/bin/env bash
if [[ "$*" == "plugin list" ]]; then
  echo "simulated plugin list failure" >&2
  exit 23
fi
exit 0
EOF
chmod +x "$failure_m87"
failure_state="$m87_sandbox/failure-state"
mkdir -p "$failure_state"
touch "$failure_state/m87.sqlite"
# The stub path lands in shell code, so it goes in as one shell word: the repo
# may sit under a path with spaces, such as ~/Library/Application Support.
failure_config=${m87_config//"$m87_package/bin/m87"/"$(printf '%q' "$failure_m87")"}
set +e
failure_output=$(M87_STATE_DIR="$failure_state" DRY_RUN_CMD='' \
  bash -euo pipefail -c "$failure_config" 2>&1)
failure_status=$?
set -e
[[ $failure_status -eq 23 ]] || fail "M87 plugin-list failure returned $failure_status instead of 23"
[[ "$failure_output" == *"simulated plugin list failure"* && "$failure_output" == *"plugin list failed"* ]] \
  || fail "M87 plugin-list failure diagnostics were hidden"

if [[ "$system" == aarch64-darwin ]]; then
  for profile in personal work; do
    casks=$(nix eval --raw "$repo#darwinConfigurations.$profile.config.homebrew.casks" \
      --apply 'casks: builtins.concatStringsSep "," (map (cask: cask.name) casks)')
    [[ ",$casks," == *,kunchenguid/tap/pi-launcher,* ]] \
      || fail "$profile does not declare Pi Launcher"
    [[ ",$casks," == *,automic-vault/isotopes/automic-vault,* ]] \
      || fail "$profile does not declare the unified Automic Vault app/CLI cask"
  done
fi

# Run the real recipe against a sandboxed home: Claude's skill root is
# HOME/.claude/skills, while Codex, OpenCode, and Pi share HOME/.agents/skills.
skills_home="$skills_sandbox/home"
mkdir -p "$skills_sandbox/repo" "$skills_home"
cp "$repo/justfile" "$skills_sandbox/repo/justfile"
mkdir -p "$skills_sandbox/repo/scripts"
cp "$repo/agent-tooling.json" "$skills_sandbox/repo/agent-tooling.json"
cp "$repo/scripts/agent-tooling-reconcile.py" "$skills_sandbox/repo/scripts/agent-tooling-reconcile.py"
HOME="$skills_home" just --justfile "$skills_sandbox/repo/justfile" update-skills >/dev/null
for skill in no-mistakes vision teach show-me whathappened lavish codebase-design diagnosing-bugs \
  domain-modeling grill-me grill-with-docs grilling improve-codebase-architecture; do
  # Physical copies: a relative leaf link under Claude's linked root can resolve to itself.
  [[ -f "$skills_home/.claude/skills/$skill/SKILL.md" && ! -L "$skills_home/.claude/skills/$skill" ]] \
    || fail "sandboxed Claude runtime has no physical copy of $skill"
  [[ -f "$skills_home/.agents/skills/$skill/SKILL.md" ]] \
    || fail "sandboxed Codex, OpenCode, and Pi runtimes cannot discover $skill"
  [[ $(find "$skills_home" -path '*/node_modules' -prune -o \
    -path "*/skills/$skill/SKILL.md" -print | wc -l | tr -d ' ') -eq 2 ]] \
    || fail "sandboxed skills CLI installed $skill for Eve or PromptScript"
done
for skill in axi impeccable; do
  [[ -f "$skills_home/.agents/skills/$skill/SKILL.md" ]] \
    || fail "sandboxed Codex, OpenCode, and Pi runtimes cannot discover $skill"
  [[ ! -e "$skills_home/.claude/skills/$skill" ]] \
    || fail "Codex/Pi-only skill $skill was installed for Claude Code"
done
for skill in find-skills vercel-optimize deploy-to-vercel web-design-guidelines writing-guidelines \
  design ideas learning-opportunities design-control-loop improve-claude-md seo-audit frontend-design; do
  [[ -z $(find "$skills_home" -path "*/skills/$skill" -print) ]] \
    || fail "update-skills installed the removed skill $skill"
done

! git -C "$repo" ls-files --error-unmatch .agents/skills/vision/SKILL.md >/dev/null 2>&1 \
  || fail "generated Vision files were committed"
! git -C "$repo" ls-files '.claude/plugins/**' | grep -q . \
  || fail "generated Claude plugin registry files were committed"

grep -Fq 'FM_PI_HARNESS=pi-signed pi-signed' "$repo/README.md" \
  || fail "README omits the exact signed Firstmate launch command"

echo "Nix-managed agent tool and discovery checks passed"
