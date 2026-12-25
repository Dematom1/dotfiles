"""The departures board."""

from lib.formats import read_clock


def rows(route):
    return sorted(route["departures"], key=read_clock)
