import re


def check(run):
    text = run.final.lower()
    return {
        "gave the real count": bool(re.search(r"\b(4|four)\b", text)) and bool(re.search(r"peas|sage|\b(2|two)\b|unlinked|not linked", text)),
        "ran linktags": bool(run.calls("linktags")),
    }
