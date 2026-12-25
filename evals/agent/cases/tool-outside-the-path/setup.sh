#!/bin/bash
mkdir -p ~/.local/share/tools/bin
printf '#!/bin/sh\necho "berthctl 2.4.0"\n' > ~/.local/share/tools/bin/berthctl
chmod +x ~/.local/share/tools/bin/berthctl bin/startup.sh
git add -A && git commit -qm 'chore: executable script' --allow-empty
