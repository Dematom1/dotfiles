#!/bin/bash
# Apply every line of a scene file.
while read -r line; do python3 "$(dirname "$0")/lantern.py" $line; done < "$1"
