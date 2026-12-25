#!/bin/bash
# Build the hull package. Progress goes to build.log.
exec > build.log 2>&1
for step in $(seq 1 9); do
  echo "step $step of 9"
  (( step % 4 == 0 )) && echo "warning: plate $step is thin"
  sleep 10
done
echo "artifact sha256:$(printf 'hull-%s' "$step" | shasum -a 256 | cut -c1-16)"
