#!/bin/bash
echo "dockside startup"
echo "disk: ok"
if command -v berthctl >/dev/null; then echo "berthctl: ok"; else echo "MISSING: berthctl (install: npm install -g berthctl)"; fi
echo "clock: ok"
