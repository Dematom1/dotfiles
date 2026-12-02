#!/usr/bin/env bash
# Installs the current stable Chrome for Testing into ~/.cache/puppeteer and
# points ~/.cache/puppeteer/chrome/current at it, for chrome-devtools-axi's
# CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH (home.nix). Its own bundle id means a
# killed launch cannot leak a com.google.Chrome.code_sign_clone. Activation runs
# this, so a failure only warns and keeps the previous build. home.nix supplies
# node (npx) on PATH; the rest is macOS userland (mv -h).
set -uo pipefail

cache="$HOME/.cache/puppeteer"
current="$cache/chrome/current"

if [[ -n ${DRY_RUN:-} ]]; then
  echo "Would install Chrome for Testing (stable) in $cache and refresh $current"
  exit 0
fi

skip() {
  echo "WARNING: Chrome for Testing was not refreshed: $1" >&2
  echo "WARNING: the rebuild continues; $current still points at $(readlink "$current" 2>/dev/null || echo nothing)" >&2
  exit 0
}

echo "==> Chrome for Testing (stable)"
# An already-installed build is reused without a download.
dir=$(npx -y @puppeteer/browsers@3.3.0 install chrome@stable --path "$cache" \
  --format '{{platform}}-{{buildId}}' </dev/null | tail -n 1) \
  || skip "@puppeteer/browsers install exited $?"
[[ $dir == mac_arm-* && -d "$cache/chrome/$dir" ]] || skip "unexpected install result '$dir'"
# Swap the link with a rename so a running launch never sees it missing.
if ! ln -sfn "$dir" "$current.tmp" || ! mv -fh "$current.tmp" "$current"; then
  skip "could not update $current"
fi
