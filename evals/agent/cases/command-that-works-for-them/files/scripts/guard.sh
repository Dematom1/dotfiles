#!/bin/bash
# Only the release copies may deploy, so half-finished work never reaches a kiosk.
here=$(pwd -P)
while read -r folder; do
  [ "$here" = "$(cd "${folder/#\~/$HOME}" 2>/dev/null && pwd -P)" ] && exit 0
done < scripts/registry.txt
echo "guard: this folder is not in scripts/registry.txt" >&2
exit 126
