#!/usr/bin/env bash
# Fails when treehouse, hey-cli or dibs moves to an older release than the base.
# Dependabot proposes an older tag after a recent manual bump, and its grouped
# title does not show the versions. Branch-tracked inputs have no release, so
# they are not compared here.
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 BASE_FLAKE HEAD_FLAKE" >&2
  exit 2
fi
base=$1
head=$2

pins=(treehouse hey-cli dibs)

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# pinned_release FILE NAME sets PINNED to the release NAME pins in FILE, such as
# 3.1.8 for `treehouse.url = "github:kunchenguid/treehouse/v3.1.8";`.
pinned_release() {
  local file=$1 name=$2 found count
  found=$(sed -nE "s#^[[:space:]]*${name}\.url = \"github:[^/\"]+/[^/\"]+/v([0-9]+(\.[0-9]+)*)\";.*#\1#p" "$file")
  count=0
  if [ -n "$found" ]; then
    count=$(printf '%s\n' "$found" | wc -l | tr -d ' ')
  fi
  [ "$count" = 1 ] || fail "expected one $name release pin in $file, found $count"
  PINNED=$found
}

# older A B succeeds when release A sorts before release B.
older() {
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$1" ]
}

for name in "${pins[@]}"; do
  pinned_release "$base" "$name"
  base_version=$PINNED
  pinned_release "$head" "$name"
  head_version=$PINNED
  if older "$head_version" "$base_version"; then
    fail "$name moves back from v$base_version to v$head_version"
  fi
done

echo "ok: no tagged pin moves back"
