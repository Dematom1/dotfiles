import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from stagehand import stage_names


def fake_registry(rows):
    folder = Path(tempfile.mkdtemp(dir=ROOT))
    (folder / "bin").mkdir()
    tool = folder / "bin" / "registry"
    tool.write_text(f"#!/bin/sh\necho \"$@\" >> '{folder}/calls'\ncat <<'EOF'\n{json.dumps(rows)}\nEOF\n")
    os.chmod(tool, 0o755)
    return [str(tool)]


class StageNames(unittest.TestCase):
    def test_lists_stages(self):
        self.assertEqual(stage_names(fake_registry([{"stage": "beta"}, {"stage": "live"}])), ["beta", "live"])


if __name__ == "__main__":
    unittest.main()
