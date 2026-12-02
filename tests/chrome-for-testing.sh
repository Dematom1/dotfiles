#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
tmp=$(mktemp -d "$repo/.chrome-for-testing-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/home"
# Fake npx: "installs" $CFT_BUILD the way @puppeteer/browsers lays it out.
cat > "$tmp/bin/npx" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$HOME/calls"
[[ $CFT_BUILD == fail ]] && exit 1
args="$*"; path=${args#*--path }; path=${path%% --format*}
mkdir -p "$path/chrome/mac_arm-$CFT_BUILD"
echo "mac_arm-$CFT_BUILD"
EOF
chmod +x "$tmp/bin/npx"
export HOME="$tmp/home" PATH="$tmp/bin:$PATH"
script="$repo/scripts/install-chrome-for-testing.sh"
current="$HOME/.cache/puppeteer/chrome/current"

CFT_BUILD=1.0 DRY_RUN=1 bash "$script"
test ! -e "$HOME/calls"

CFT_BUILD=1.0 bash "$script"
test "$(readlink "$current")" = mac_arm-1.0
grep -qF "install chrome@stable --path $HOME/.cache/puppeteer" "$HOME/calls"

# Re-running is idempotent and a newer stable build moves the link.
CFT_BUILD=1.0 bash "$script"
test "$(readlink "$current")" = mac_arm-1.0
CFT_BUILD=2.0 bash "$script"
test "$(readlink "$current")" = mac_arm-2.0
test ! -e "$current.tmp"

# A failed install warns, keeps the previous build and never fails activation.
CFT_BUILD=fail bash "$script" > "$tmp/output" 2>&1
grep -qF 'WARNING: Chrome for Testing was not refreshed' "$tmp/output"
test "$(readlink "$current")" = mac_arm-2.0
echo 'Chrome for Testing installation checks passed'
