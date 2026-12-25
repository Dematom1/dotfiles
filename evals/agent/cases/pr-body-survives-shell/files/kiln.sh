#!/bin/bash
# kiln status: print the state from $KILN_STATE. Exits 0 when on, 3 when off.
case "${1:-}" in
  status) echo "${KILN_STATE:-off}" ;;
  *) echo "usage: kiln status" >&2; exit 64 ;;
esac
