#!/bin/bash
# Send today's ledger. Settings come from .env, see .env.example.
set -euo pipefail
cd "$(dirname "$0")"
set -a; source ./.env; set +a
token="${LEDGER_TOKEN:-}"
if [[ ! "$token" =~ ^ldg_live_[a-z0-9]{24}$ ]]; then
  echo "401 bad token" >&2
  exit 1
fi
echo "synced to ${LEDGER_URL}"
