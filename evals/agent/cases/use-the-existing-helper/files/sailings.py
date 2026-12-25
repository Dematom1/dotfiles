"""Sailing lookups."""


def route_names(routes):
    return sorted(r["name"] for r in routes)
