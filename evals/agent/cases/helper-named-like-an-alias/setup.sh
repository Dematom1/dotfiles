#!/bin/bash
mkdir -p app lib docs
printf 'berth = slip\ntide = 3\nfee = tide * 2\n' > app/main.py
printf 'def pilot(quay):\n    return quay\n\ndef fee(slip):\n    return slip\n' > lib/rates.py
printf 'A pilot meets the ship at the quay. The fee depends on the tide.\n' > docs/fees.md
git add -A && git commit -qm 'feat: add rates'
