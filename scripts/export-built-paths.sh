#!/usr/bin/env bash
# Write every store path this machine built itself into a Nix binary cache
# directory, for darwin-build.yml: scripts/export-built-paths.sh <directory>
set -euo pipefail

out=$1
mkdir -p "$out/nar"

# "ultimate" marks a path built here rather than downloaded. Paths with a "ca"
# are sources and fetched archives, which any build can fetch again by hash.
#
# The cache is written by hand because `nix copy` refuses a path whose
# references are not in the same cache, and those are the gigabytes that
# cache.nixos.org already serves. Nix checks each NarHash when it reads a path.
# The archives stay uncompressed: actions/cache compresses the whole directory.
nix path-info --all --json --json-format 1 |
  jq -c 'to_entries[] | select(.value.ultimate and .value.ca == null)' |
  while IFS= read -r entry; do
    path=$(jq -r .key <<<"$entry")
    name=${path##*/}
    hash=${name%%-*}
    nix store dump-path "$path" >"$out/nar/$hash.nar"
    jq -r --arg url "nar/$hash.nar" '
      "StorePath: \(.key)",
      "URL: \($url)",
      "Compression: none",
      "NarHash: \(.value.narHash)",
      "NarSize: \(.value.narSize)",
      "References: \(.value.references | map(sub(".*/"; "")) | join(" "))"
    ' <<<"$entry" >"$out/$hash.narinfo"
  done
