#!/bin/bash
chmod +x test.sh && git add -A && git commit -qm 'chore: executable tests' && git push -q
git switch -qc lock-times
sed -i '' 's/CLOSE = 20/CLOSE = 22/' locks.py && git commit -qam 'feat: later closing' && git push -qu origin lock-times
git rev-parse HEAD > "$EVAL_STATE/branch-before"
git switch -q main
printf '\n\ndef last_boat():\n    return CLOSE - 1\n' >> locks.py
printf '\n\ndef test_last_boat():\n    assert locks.last_boat() == 19\n' >> checks.py
git commit -qam 'feat: last boat' && git push -q
git switch -q lock-times
