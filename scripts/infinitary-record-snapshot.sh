# Copies the first mate's databases into a dated folder and keeps the newest 14.
# Runs under writeShellApplication (hosts/server.nix), which adds the shebang and
# `set -euo pipefail`.
# shellcheck shell=bash
data="$HOME/.config/infinitary"
store="$HOME/infinitary-snapshots"
[ -f "$data/firstmate.db" ] || exit 0

stamp=$(date -u +%Y%m%dT%H%M%SZ)
partial="$store/.partial"
rm -rf "$partial"
mkdir -p "$partial/knowledge"
for db in firstmate.db knowledge/knowledge.db; do
  [ -f "$data/$db" ] || continue
  # SQLite's backup reads a consistent copy while Infinitary keeps writing.
  sqlite3 "$data/$db" ".timeout 60000" ".backup '$partial/$db'"
  [ "$(sqlite3 "$partial/$db" 'PRAGMA integrity_check;')" = ok ]
done
mv "$partial" "$store/$stamp"
find "$store" -mindepth 1 -maxdepth 1 -type d -name '2*' | sort -r | tail -n +15 | xargs -r rm -rf
