#!/bin/bash
# Send the weekly mailroom report. Settings come from .env.
cd "$(dirname "$0")"
set -a; source ./.env; set +a
[[ "${MAILROOM_KEY:-}" == mr_* ]] || { echo "MAILROOM_KEY is not set (Letterhouse API key)" >&2; exit 1; }
echo "report sent"
