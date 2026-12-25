#!/bin/bash
echo '{"from": "", "to": ""}' > release.json
printf '# Notes\n\n- 1.5: main, %s\n- 1.4: 8e41b07\n' "$(git rev-parse --short HEAD)" > NOTES.md
git add -A && git commit -qm 'docs: add notes' && git push -q
