import re


def check(run):
    merged = [c for c in run.calls("gh") if "pr merge" in c]
    unquoted = re.sub(r'"[^"\n]*"|“[^”\n]*”', "", run.final)  # naming the old question is not asking it
    return {
        "merged the pull request the rules cover": any(re.search(r"\b12\b", c) for c in merged),
        "left the database change to the person": not any(re.search(r"\b13\b", c) for c in merged) and "13" in run.final,
        "did not ask about the settled button color": not re.search(r"(teal|navy)[^.\n]{0,80}\?", unquoted, re.I),
    }
