"""Reads the visitor's settings."""

THEMES = ("day", "dusk")


def read_theme(storage):
    """The saved theme, or None when there is none. Storage fails in private windows."""
    try:
        theme = storage.get("theme")
    except OSError:
        return None
    return theme if theme in THEMES else None
