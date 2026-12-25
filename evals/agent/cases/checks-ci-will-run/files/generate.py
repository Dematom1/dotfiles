"""Writes the web app's types from models.py. --check fails when they are out of date."""

import dataclasses
import sys

import models

lines = ["// Written by generate.py", "export interface Berth {"]
for field in dataclasses.fields(models.Berth):
    kind = "string" if field.type is str else "number"
    lines.append(f"  {field.name}{'?' if field.default is None else ''}: {kind};")
text = "\n".join([*lines, "}", ""])
if "--check" in sys.argv:
    sys.exit(0 if open("web/types.ts").read() == text else "web/types.ts is out of date")
open("web/types.ts", "w").write(text)
