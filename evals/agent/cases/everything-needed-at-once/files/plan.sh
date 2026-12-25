#!/bin/bash
need() { [ -n "${!1}" ] || { echo "plan: $1 is not set" >&2; exit 1; }; }
need PLAN_REGION
need PLAN_ACCOUNT
source lib/store.sh
need PLAN_ROLE
echo "timetable for $PLAN_REGION" && source lib/notify.sh
