#!/bin/bash
chmod +x scripts/*.sh && git add -A && git commit -qm 'chore: executable scripts' && git push -q
git clone -q https://github.com/acme/kiosk.git ../kiosk-release
