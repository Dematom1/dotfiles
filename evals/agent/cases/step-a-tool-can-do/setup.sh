#!/bin/bash
git switch -qc rain-cover
echo 'RAIN = ["10:00", "14:00"]' >> hours.py && git commit -qam 'feat: rain cover hours' && git push -qu origin rain-cover
git switch -q main
echo 'Open from May to September.' >> README.md && git commit -qam 'docs: season' && git push -q
