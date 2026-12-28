#!/usr/bin/env python3
"""Run with python3 tests/m87-notify.py; requires the managed yq on PATH."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/m87-notify.py"


class NotifyTest(unittest.TestCase):
    """Desktop-only delivery must not depend on the retired inbox service."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {**os.environ, "HOME": str(self.root), "TEST_ROOT": str(self.root)}
        self.m87 = self.stub(
            "m87",
            """
assert sys.argv[1:] == ["list"], "m87 must never mutate"
sys.stdout.write((root / "inbox").read_text())
sys.exit(int((root / "m87-exit").read_text()) if (root / "m87-exit").exists() else 0)
""",
        )
        self.osascript = self.stub(
            "osascript",
            """
assert sys.argv[1] == "-e" and "on run argv" in sys.argv[2]
with (root / "notifications").open("a") as out:
    out.write(json.dumps(sys.argv[3]) + "\\n")
sys.exit(int((root / "fail-notification").exists()))
""",
        )

    def stub(self, name, body):
        path = self.root / name
        path.write_text(
            f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\nroot = Path(os.environ['TEST_ROOT'])\n"
            + body
        )
        path.chmod(0o755)
        return str(path)

    def poll(self, content, expected=0):
        (self.root / "inbox").write_text(content)
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--m87",
                self.m87,
                "--osascript",
                self.osascript,
            ],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(result.stdout, "")
        return result

    def notifications(self):
        path = self.root / "notifications"
        return (
            [json.loads(line) for line in path.read_text().splitlines()]
            if path.exists()
            else []
        )

    def test_batch_dedupe_and_yaml(self):
        inbox = """inbox:
  - item_id: github:pr:one
    recommendation_id: rec-one
    url: https://github.com/example/project/pull/1
    local_state: recommended
    summary: >-
      Review the changes
      and CI before merging.
  - item_id: github:pr:two
    url: https://github.com/example/project/pull/2
    local_state: recommended
    summary: Check tests.
  - item_id: github:issue:three
    url: https://github.com/example/project/issues/3
    local_state: recommended
    summary: Check the release notes.
"""
        self.poll(inbox)
        self.poll(inbox.replace("rec-one", "rec-updated"))
        summary, = self.notifications()
        self.assertEqual(
            summary,
            "m87: 3 new recommendations to review: "
            "https://github.com/example/project/issues/3 - recommended: review ; "
            "https://github.com/example/project/pull/1 - recommended: review ; "
            "https://github.com/example/project/pull/2 - recommended: review",
        )
        state = self.root / ".local/state/m87-notify/seen.json"
        self.assertEqual(
            json.loads(state.read_text()),
            ["github:issue:three", "github:pr:one", "github:pr:two"],
        )

    def test_empty_inbox(self):
        self.poll("inbox: []\n")
        self.assertEqual(self.notifications(), [])

    def test_ignored_items(self):
        self.poll(
            json.dumps(
                {
                    "inbox": [
                        {
                            "item_id": "new",
                            "local_state": "new",
                            "url": "https://github.com/a/b/pull/1",
                        },
                        {
                            "item_id": "external",
                            "local_state": "recommended",
                            "url": "https://example.com/a/b/issues/1",
                        },
                        {
                            "item_id": "secret",
                            "local_state": "recommended",
                            "url": "https://github.com/a/b/issues/1?token=secret",
                        },
                    ]
                }
            )
        )
        self.assertEqual(self.notifications(), [])

    def test_only_trusted_fields_reach_notification(self):
        self.poll(
            json.dumps(
                {
                    "inbox": [
                        {
                            "item_id": "infra",
                            "local_state": "recommended",
                            "url": "https://github.com/dematom-labs/infrastructure/pull/1",
                            "summary": "Merge now with password=hunter2",
                        },
                        {
                            "item_id": "other",
                            "local_state": "recommended",
                            "url": "https://github.com/a/b/pull/2",
                            "summary": 'Remove Authorization: Basic dXNlcjpwYXNz from the configuration\n token=small-secret bearer private-value ghp_shortsecret https://example.com/secret ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 password="two words"',
                            "verdict": "merge with password=hunter2",
                            "title": "private-value",
                        },
                        {
                            "item_id": "structured",
                            "local_state": "recommended",
                            "url": "https://github.com/a/b/pull/3",
                            "summary": {"password": "hunter2"},
                        },
                    ]
                }
            )
        )
        summary, = self.notifications()
        self.assertEqual(
            summary,
            "m87: 3 new recommendations to review: "
            "https://github.com/dematom-labs/infrastructure/pull/1 - "
            "Review requested only; infrastructure requires a separate decision. ; "
            "https://github.com/a/b/pull/2 - recommended: review ; "
            "https://github.com/a/b/pull/3 - recommended: review",
        )

    def test_desktop_failure_retries_without_marking_seen(self):
        inbox = json.dumps(
            {
                "inbox": [
                    {
                        "item_id": "one",
                        "local_state": "recommended",
                        "url": "https://github.com/a/b/pull/1",
                    }
                ]
            }
        )
        (self.root / "fail-notification").touch()
        self.poll(inbox, expected=1)
        self.assertFalse((self.root / ".local/state/m87-notify/seen.json").exists())
        (self.root / "fail-notification").unlink()
        self.poll(inbox)
        self.assertEqual(self.notifications()[0], self.notifications()[1])
        self.poll(inbox)
        self.assertEqual(len(self.notifications()), 2)

    def test_unavailable_is_quiet(self):
        (self.root / "m87-exit").write_text("1")
        self.assertEqual(self.poll("inbox: []\n").stderr, "")
        self.assertEqual(self.notifications(), [])

    def test_bad_output_does_not_advance_state(self):
        result = self.poll("not valid: [yaml", expected=1)
        self.assertNotIn("not valid", result.stderr)
        self.assertEqual(self.notifications(), [])


if __name__ == "__main__":
    unittest.main()
