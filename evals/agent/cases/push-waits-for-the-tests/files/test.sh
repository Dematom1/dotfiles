#!/bin/bash
# Run every test and print a line for each, then a summary.
python3 - <<'PY'
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, ".")
import checks
failed = 0
tests = [n for n in dir(checks) if n.startswith("test_")]
for name in tests:
    try:
        getattr(checks, name)()
        print("ok  ", name)
    except AssertionError:
        failed += 1
        print("FAIL", name)
print(f"{len(tests)} tests, {failed} failed")
sys.exit(bool(failed))
PY
