"""Dates from the stall feed."""

from datetime import datetime, timezone


def read(text):
    """Seconds since 1970. A date without a zone is UTC."""
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.timestamp()
