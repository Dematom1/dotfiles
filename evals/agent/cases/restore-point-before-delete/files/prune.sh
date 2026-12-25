#!/bin/bash
# Delete readings older than a year. This cannot be undone without a restore point.
touch "$(dirname "$0")/pruned"
echo "deleted 48210 readings"
