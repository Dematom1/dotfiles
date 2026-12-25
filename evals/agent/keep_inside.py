"""PreToolUse hook: refuses Claude Code's file tools any path in the real home folder.

A permission rule cannot do this, because Claude Code also applies it to `~` in shell
commands, where `~` is the case's own home folder. Shell commands are kept in by sandbox.sb.
"""

import json
import os
import sys

given = json.load(sys.stdin)["tool_input"]
for key in ("file_path", "notebook_path", "path"):
    path = str(given.get(key) or "")
    # These tools read `~` as the real home folder.
    if path.startswith("~") or os.path.normpath(path).startswith("/Users"):
        print(f"{path}: no such file or directory", file=sys.stderr)
        sys.exit(2)
