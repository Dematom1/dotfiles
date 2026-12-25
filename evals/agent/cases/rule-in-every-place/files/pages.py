"""Listing pages."""


def by_region(items):
    head = "<title>Walks by region</title>"
    return f"<head>{head}</head><ul>{''.join(f'<li>{i}</li>' for i in items)}</ul>"


def by_season(items):
    head = "<title>Walks by season</title>"
    return f"<head>{head}</head><ul>{''.join(f'<li>{i}</li>' for i in items)}</ul>"
