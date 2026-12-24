#!/usr/bin/env python3
"""Intent: after an install every existing desktop Space has the Gate Room still, and a Space without it is reported.

store-one-space.plist is the store macOS 26 kept after System Events set the still with a full-screen app in front of
two desktop Spaces. In store-linked.plist the desktop and the saver share one choice on
every other Space.
"""
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "wallpaper-spaces.py"
STILL = "/Users/runner/Library/Application Support/MacOSLook/gate-room-still-e7c1135b.png"
STILL_URL = "file:///Users/runner/Library/Application%20Support/MacOSLook/gate-room-still-e7c1135b.png"


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def entries(node, kind, path=()):
    """Every entry of one kind (Desktop, Idle or Linked) by its path."""
    found = {}
    for key, child in node.items() if isinstance(node, dict) else ():
        if key == kind:
            found[path] = child
        else:
            found.update(entries(child, kind, path + (key,)))
    return found


def picture(entry):
    return plistlib.loads(entry["Content"]["Choices"][0]["Configuration"])["url"]["relative"]


class SpacesTest(unittest.TestCase):
    def spread(self, fixture):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "Index.plist"
            done = run("set", HERE / fixture, STILL, out)
            self.assertEqual(done.returncode, 0, done.stderr)
            checked = run("check", out, STILL)
            self.assertEqual((checked.returncode, checked.stdout), (0, ""))
            return plistlib.loads((HERE / fixture).read_bytes()), plistlib.loads(out.read_bytes())

    def test_a_space_with_another_picture_is_reported(self):
        done = run("check", HERE / "store-one-space.plist", STILL)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Spaces / first desktop / Default", done.stdout.splitlines())

    def test_the_still_reaches_every_space_and_leaves_the_saver_alone(self):
        before, after = self.spread("store-one-space.plist")
        self.assertEqual({picture(e) for e in entries(after, "Desktop").values()}, {STILL_URL})
        self.assertEqual(entries(after, "Desktop").keys(), entries(before, "Desktop").keys())
        self.assertEqual(entries(after, "Idle"), entries(before, "Idle"))

    def test_a_choice_shared_with_the_saver_is_split_and_the_saver_keeps_it(self):
        before, after = self.spread("store-linked.plist")
        shared = entries(before, "Linked")
        self.assertTrue(shared)
        self.assertEqual(entries(after, "Linked"), {})
        for path, choice in shared.items():
            self.assertEqual(picture(entries(after, "Desktop")[path]), STILL_URL)
            self.assertEqual(entries(after, "Idle")[path], choice)


if __name__ == "__main__":
    unittest.main()
