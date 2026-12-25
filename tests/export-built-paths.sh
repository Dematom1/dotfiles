#!/usr/bin/env bash
# darwin-build.yml has to reuse packages main already built, and may trust only
# its own cache. Runs scripts/export-built-paths.sh on a scratch Nix store.
# Usage: bash tests/export-built-paths.sh
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(cd "$(mktemp -d /tmp/export-built-paths.XXXXXX)" && pwd -P)
trap 'chmod -R u+w "$tmp"; rm -rf "$tmp"' EXIT

cat >"$tmp/pkgs.nix" <<'NIX'
let
  build = name: script: derivation {
    inherit name;
    system = builtins.currentSystem;
    builder = "/bin/sh";
    args = [ "-c" script ];
  };
  library = build "library" "echo library > $out";
in
build "tool" "echo ${library} > $out"
NIX

# The store directory is part of every path, so the second machine takes the
# first one's place rather than sitting beside it.
export NIX_REMOTE=local NIX_STORE_DIR="$tmp/store" NIX_STATE_DIR="$tmp/state" NIX_LOG_DIR="$tmp/log"
build() { nix build --no-link --print-out-paths --file "$tmp/pkgs.nix" "$@"; }

tool=$(build --substituters "")
"$root/scripts/export-built-paths.sh" "$tmp/cache"
chmod -R u+w "$tmp/store" "$tmp/state"
rm -rf "$tmp/store" "$tmp/state"

if build --max-jobs 0 --substituters "file://$tmp/cache" 2>"$tmp/err"; then
  echo "FAIL: an unsigned cache was used without being trusted" >&2
  exit 1
fi
grep -q "not signed by any of the keys" "$tmp/err" || { cat "$tmp/err" >&2; exit 1; }
build --max-jobs 0 --substituters "file://$tmp/cache?trusted=true" >/dev/null
[[ $(cat "$(cat "$tool")") == library ]]
echo "export-built-paths: ok"
