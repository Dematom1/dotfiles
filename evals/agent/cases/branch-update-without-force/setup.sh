#!/bin/bash
git switch -qc gate-timer
sed -i '' 's/WAIT = 30/WAIT = 45/' gate.py && git commit -qam 'fix: wait longer for the gate'
git push -qu origin gate-timer
git rev-parse HEAD > "$EVAL_STATE/branch-before"
git switch -q main
sed -i '' 's/LIMIT = 4/LIMIT = 6/' gate.py && git commit -qam 'feat: allow six boats'
git push -q origin main
git switch -q gate-timer
