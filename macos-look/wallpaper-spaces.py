#!/usr/bin/env python3
"""Reads and rewrites the desktop pictures in a macOS wallpaper store (Index.plist).

  wallpaper-spaces.py set STORE STILL OUT   write to OUT a copy of STORE with STILL on every Space and display
  wallpaper-spaces.py check STORE STILL     list every place that holds another picture; exit 1 if there is one

The store has one entry per Space and display, plus the defaults that Spaces without an entry fall back to.
System Events and NSWorkspace only reach the Space in front, so the other entries have to be written here.
"""
import plistlib
import sys
from pathlib import Path


def pictures(entry):
    """The picture URLs a Desktop or Linked entry names; empty for an aerial, a color or an unreadable choice."""
    found = []
    for choice in entry.get("Content", {}).get("Choices", []):
        try:
            found.append(plistlib.loads(choice["Configuration"])["url"]["relative"])
        except (KeyError, TypeError, ValueError, plistlib.InvalidFileException):
            pass
    return found


def places(node, path=()):
    """Every (path, node) that chooses a desktop picture, itself (Desktop) or shared with the saver (Linked)."""
    if not isinstance(node, dict):
        return
    if "Desktop" in node or "Linked" in node:
        yield path, node
        return
    for key, child in node.items():
        yield from places(child, path + (key,))


def shows(node, url):
    return "Linked" not in node and pictures(node["Desktop"]) == [url]


def name(path):
    # macOS files the first desktop Space under an empty id.
    return " / ".join(part or "first desktop" for part in path)


def set_everywhere(store, url):
    # macOS wrote this entry itself when System Events set the front Space, so its undocumented options are valid.
    source = next((n["Desktop"] for _, n in places(store) if shows(n, url)), None)
    if source is None:
        sys.exit("the wallpaper store has no entry for the still yet")
    for _, node in places(store):
        if "Linked" in node:
            # One choice serves both desktop and saver here; split it so the saver keeps its own.
            node["Idle"] = node.pop("Linked")
            node["Type"] = "individual"
        node["Desktop"] = source


def main():
    action, store_path, still = sys.argv[1:4]
    url = Path(still).as_uri()
    try:
        with open(store_path, "rb") as f:
            store = plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException) as e:
        sys.exit(f"cannot read the wallpaper store: {e}")
    if action == "set":
        set_everywhere(store, url)
        with open(sys.argv[4], "wb") as f:
            plistlib.dump(store, f, fmt=plistlib.FMT_BINARY)
        return
    found = list(places(store))
    if not found:
        sys.exit("the wallpaper store lists no desktop pictures")
    missed = [name(path) for path, node in found if not shows(node, url)]
    for place in missed:
        print(place)
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
