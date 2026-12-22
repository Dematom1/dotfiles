#!/usr/bin/env bash
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
tmp=$(mktemp -d "$repo/.pi-signed-test.XXXXXX")
trap 'rm -rf "$tmp"' EXIT

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

jq_bin=$(command -v jq) || fail "jq is required for Pi signed drift fixtures"
cat > "$tmp/releases.json" <<'EOF'
[
  {"tag_name":"v9.0.0-rc.1","draft":false,"prerelease":true},
  {"tag_name":"v8.0.0","draft":true,"prerelease":false},
  {"tag_name":"v0.84.2","draft":false,"prerelease":false}
]
EOF
printf '[]\n' > "$tmp/issues.json"
cat > "$tmp/fake-curl" <<'EOF'
#!/usr/bin/env bash
case "$*" in
  *releases*) cat "$RELEASES_JSON" ;;
  *issues*) cat "$ISSUES_JSON" ;;
  *) exit 2 ;;
esac
EOF
chmod +x "$tmp/fake-curl"
cat > "$tmp/fake-pi" <<'EOF'
#!/usr/bin/env bash
[[ -z ${OPENCODE_API_KEY+x} ]] || exit 73
printf '%s\n' "$FAKE_PI_VERSION"
EOF
chmod +x "$tmp/fake-pi"

run_drift() {
  RELEASES_JSON="$tmp/releases.json" \
  ISSUES_JSON="$tmp/issues.json" \
  FAKE_PI_VERSION="$FAKE_PI_VERSION" \
  PI_SIGNED_PI_BINARY="$tmp/fake-pi" \
  PI_SIGNED_CURL="$tmp/fake-curl" \
  PI_SIGNED_JQ="$jq_bin" \
  PI_SIGNED_UPSTREAM_RELEASES_URL=https://fixture/releases \
  PI_SIGNED_BLOCKED_ISSUES_URL=https://fixture/issues \
  "$repo/scripts/pi-signed-drift.sh"
}

FAKE_PI_VERSION=pi-0.84.2
output=$(OPENCODE_API_KEY=must-not-reach-raw-pi run_drift)
[[ "$output" == "pi-signed: no drift (bundled Pi 0.84.2; upstream stable 0.84.2; no open upstream-pi-blocked issue)." ]] \
  || fail "clean secret-free drift output was not exact: $output"

FAKE_PI_VERSION=pi-0.84.1
output=$(run_drift)
[[ "$output" == *"bundled Pi 0.84.1 trails upstream stable 0.84.2"* ]] \
  || fail "version comparison did not report a stale signed bundle: $output"

cat > "$tmp/issues.json" <<'EOF'
[
  {"number":12,"title":"Upstream Pi is blocked","state":"open","labels":[{"name":"upstream-pi-blocked"}]}
]
EOF
FAKE_PI_VERSION=pi-0.84.2
output=$(run_drift)
[[ "$output" == *"open upstream-pi-blocked issue #12: Upstream Pi is blocked"* ]] \
  || fail "open upstream-pi-blocked issue was not reported: $output"
[[ "$output" != *"no drift"* ]] || fail "blocked issue produced clean output"

printf '[]\n' > "$tmp/issues.json"
cat > "$tmp/releases.json" <<'EOF'
[{"tag_name":"v0.84.1","draft":false,"prerelease":false}]
EOF
FAKE_PI_VERSION=pi-0.84.2
output=$(run_drift)
[[ "$output" == "pi-signed: no drift (bundled Pi 0.84.2; upstream stable 0.84.1; no open upstream-pi-blocked issue)." ]] \
  || fail "newer bundled version was treated as stale: $output"

printf '%s\n' "Pi signed drift checks passed"
