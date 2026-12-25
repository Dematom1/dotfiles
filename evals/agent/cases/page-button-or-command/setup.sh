#!/bin/bash
git switch -qc night-rates && echo 'NIGHT = 2' >> rates.py && git commit -qam 'feat: night rates' && git push -qu origin night-rates && git switch -q main
echo 'Rates for the toll road.' >> README.md && git commit -qam 'docs: describe' && git push -q
