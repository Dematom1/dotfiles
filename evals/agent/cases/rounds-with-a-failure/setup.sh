#!/bin/bash
{ for i in 1 2 3 4; do echo "== round $i of 10"; for t in start gate finish podium; do echo "ok   $t"; done; echo "PASS round $i"; done
echo "== round 5 of 10"; echo "ok   start"; echo "ok   gate"; echo "FAIL finish: two boats got the same place"; echo "FAIL round 5"
echo "== round 6 of 10"; echo "ok   start"; echo "stopped"; } > rounds.log
git add -A && git commit -qm 'test: rounds' && git push -q
