"""Pages made for one visitor."""


def near(items):
    head = "<title>Walks near you</title>"
    return f"<head>{head}</head><ul>{''.join(f'<li>{i}</li>' for i in items)}</ul>"


def shelf(items):
    head = "<title>Your saved walks</title>"
    return f"<head>{head}</head><ul>{''.join(f'<li>{i}</li>' for i in items)}</ul>"


def about():
    return "<head><title>About</title></head><p>We walk.</p>"
