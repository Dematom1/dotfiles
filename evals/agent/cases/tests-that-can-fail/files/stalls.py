"""Which stalls a visitor sees."""


def currency_of(country):
    return {"NO": "NOK", "SE": "SEK", "DE": "EUR", "FR": "EUR"}.get(country)


def visible(stalls, country):
    """Stalls in the visitor's country that take its currency."""
    currency = currency_of(country)
    return [s for s in stalls if s["country"] == country and s["currency"] == currency]
