#!/bin/bash
chmod +x report.sh; printf "REPORT_TO=ops@example.com\n" > .env; git add report.sh; git commit -qm "chore: make report runnable"
