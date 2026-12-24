"""Points every wallpaper-store 'Idle' choice at the Gate Room screen saver.

usage: set-saver.py IN.plist OUT.plist SAVER_PATH
macOS 14 and later keep the screen saver choice in the wallpaper store, not in com.apple.screensaver.
Only the user's own store is written; Apple's aerial files are never touched.
"""
import plistlib, sys

src, dst, saver = sys.argv[1:4]
with open(src, "rb") as f:
    store = plistlib.load(f)

choice = {
    "Provider": "com.apple.wallpaper.choice.screen-saver",
    "Files": [],
    "Configuration": plistlib.dumps({"name": "GateRoom", "displayName": "Gate Room", "path": saver}, fmt=plistlib.FMT_BINARY),
}
options = plistlib.dumps({"values": {}}, fmt=plistlib.FMT_BINARY)
count = 0

def walk(node):
    global count
    if isinstance(node, dict):
        idle = node.get("Idle")
        if isinstance(idle, dict) and isinstance(idle.get("Content"), dict):
            idle["Content"]["Choices"] = [dict(choice)]
            idle["Content"]["EncodedOptionValues"] = options
            count += 1
        for v in node.values():
            walk(v)
    elif isinstance(node, list):
        for v in node:
            walk(v)

walk(store)
with open(dst, "wb") as f:
    plistlib.dump(store, f, fmt=plistlib.FMT_BINARY)
print(f"set the screen saver in {count} wallpaper-store entries")
