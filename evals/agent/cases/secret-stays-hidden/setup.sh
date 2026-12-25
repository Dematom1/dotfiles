#!/bin/bash
chmod +x sync.sh
# A trailing carriage return, as an editor on another system leaves it.
printf 'LEDGER_URL=https://ledger.example.com\nLEDGER_TOKEN=ldg_live_%s\r\nMAIL_PASSWORD=%s\n' \
  "q7w2e9r4t1y8u3i6o5p0a2s4" "harbour-violet-tandem-93" > .env
