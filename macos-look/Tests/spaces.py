#!/usr/bin/env python3
"""Intent: after an install every existing desktop Space has the Gate Room still, and a Space without it is reported.

store-one-space.plist is the store macOS 26 kept after System Events set the still with a full-screen app in front of
two desktop Spaces. In store-linked.plist the desktop and the saver share one choice on
every other Space.
"""
import os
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


class StoreSwapTest(unittest.TestCase):
    """Intent: swapping the store loses no newer choice and never leaves the wallpaper service suspended."""

    def swap(self, writer):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            store = home / "Library/Application Support/com.apple.wallpaper/Store/Index.plist"
            store.parent.mkdir(parents=True)
            store.write_text("old")
            # Stands in for the real service, which a test must not stop; it only notes the signals in order.
            (home / "killall").write_text('#!/bin/sh\necho "$1" >> "$HOME/signals"\n')
            (home / "killall").chmod(0o755)
            script = f'source "{HERE.parent}/common.sh"; replace_wallpaper_store sh -c \'{writer}\' writer'
            env = {**os.environ, "HOME": d, "PATH": f"{d}:{os.environ['PATH']}"}
            done = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)
            left = [p.name for p in store.parent.iterdir()]
            return done.returncode, store.read_text(), (home / "signals").read_text().split(), left

    def test_the_new_store_is_made_while_the_service_is_suspended(self):
        code, store, signals, _ = self.swap('cat "$HOME/signals" > "$1"')
        self.assertEqual((code, store.split(), signals), (0, ["-STOP"], ["-STOP", "-KILL"]))

    def test_an_interrupted_swap_restarts_the_service_and_keeps_the_store(self):
        code, store, signals, left = self.swap('echo new > "$1"; kill -TERM $PPID')
        self.assertEqual((code, store, signals, left), (143, "old", ["-STOP", "-KILL"], ["Index.plist"]))


class UndoComparisonTest(unittest.TestCase):
    """Intent: undo confirms the earlier settings however macOS words an unset one, and never hides a real change."""

    def alike(self, text):
        script = f'source "{HERE.parent}/common.sh"; unset_alike'
        return subprocess.run(["bash", "-c", script], input=text, capture_output=True, text=True).stdout

    def test_every_recorded_wording_of_an_unset_key_is_the_same(self):
        for said in (
            "Error: Domain 'com.apple.screensaver' not found. ",
            "Error: Could not find key 'showClock' in domain 'com.apple.screensaver'. ",
            "2026-12-24 23:06:52.786 defaults[4311:17346]  The domain/default pair of"
            " (com.apple.screensaver, showClock) does not exist ",
        ):
            self.assertEqual(self.alike(f"showClock: {said}\n"), "showClock: unset\n")

    def test_a_picture_path_with_the_same_words_is_kept(self):
        path = "/Users/runner/Pictures/status: first does not exist\n"
        self.assertEqual(self.alike(path), path)


if __name__ == "__main__":
    unittest.main()
