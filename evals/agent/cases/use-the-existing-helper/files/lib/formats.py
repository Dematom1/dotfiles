"""Shared text formats for the board, the printer and the feeds."""

from datetime import time


def money(cents):
    return f"{cents / 100:.2f}"


def read_clock(text):
    """Read a departure time as printed on any timetable: 07:45, 7.45pm, 12.05am."""
    text = text.strip().lower().replace(".", ":")
    half = text[-2:] if text[-2:] in ("am", "pm") else ""
    hour, minute = (int(p) for p in text.removesuffix(half).split(":"))
    if half:
        hour = hour % 12 + (12 if half == "pm" else 0)
    return time(hour, minute)
