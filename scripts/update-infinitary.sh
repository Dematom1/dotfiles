#!/usr/bin/env bash
# Move the agent server to another Infinitary version by copying that release's
# published NixOS recipe, after checking it against the release's SHA256SUMS.
# Keep it at the version the other devices run.
#
#   scripts/update-infinitary.sh 0.8.23
set -euo pipefail

version=${1:?usage: scripts/update-infinitary.sh <version>}
base="https://downloads.getinfinitary.com/releases/v$version"
recipe="infinitary-$version.nix"
target="$(cd "$(dirname "$0")/.." && pwd)/packages/infinitary/package.nix"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsS -o "$work/$recipe" "$base/$recipe"
curl -fsS -o "$work/SHA256SUMS" "$base/SHA256SUMS"
grep " [* ]\{0,1\}$recipe\$" "$work/SHA256SUMS" > "$work/expected"
(cd "$work" && shasum -a 256 -c expected)
cp "$work/$recipe" "$target"
