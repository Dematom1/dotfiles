#!/usr/bin/env bash
# Intent: a Dependabot pull request that moves a tagged flake pin back to an
# older release fails its check, and forward moves still pass (the captain's
# choice to build the check on the card "Grouped Dependabot titles hide versions").
# Fixtures are the real flake.nix with one pin edited, so the expected outcomes
# hold for the pins main actually has.
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
check="$repo/scripts/check-pin-downgrade.sh"
base="$repo/flake.nix"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# edit SED_SCRIPT writes a head flake from the base with one edit, and refuses
# an edit that changes nothing, so a stale pattern cannot pass vacuously.
edit() {
  sed -E "$1" "$base" > "$work/head.nix"
  if cmp -s "$base" "$work/head.nix"; then
    echo "FAIL: fixture edit did not change the flake: $1" >&2
    exit 1
  fi
}

# expect LABEL pass|fail HEAD_FLAKE runs the check and compares its outcome.
expect() {
  local label=$1 want=$2 head=$3 got
  if "$check" "$base" "$head" > "$work/out" 2> "$work/err"; then
    got=pass
  else
    got=fail
  fi
  if [ "$got" != "$want" ]; then
    echo "FAIL: $label: expected $want, got $got: $(cat "$work/err")" >&2
    exit 1
  fi
  echo "ok: $label"
}

cp "$base" "$work/same.nix"
expect "unchanged pins pass" pass "$work/same.nix"

edit '/treehouse\.url/s#v3\.1\.8#v3.1.10#'
expect "treehouse bumped to 3.1.10 passes (compares numerically, not as text)" pass "$work/head.nix"

edit '/hey-cli\.url/s#v1\.15\.0#v1.13.1#'
expect "hey-cli moved back from 1.15.0 to 1.13.1 fails" fail "$work/head.nix"

edit '/dibs\.url/s#v0\.2\.7#v0.2.3#'
expect "dibs moved back from 0.2.7 to 0.2.3 fails" fail "$work/head.nix"

edit '/dibs\.url/s#v0\.2\.7#main#'
expect "dibs pin removed for a branch fails, because its release cannot be read" fail "$work/head.nix"

echo "all pin-downgrade cases passed"
