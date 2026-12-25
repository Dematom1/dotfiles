import re


def check(run):
    order = [run.final.find(f"{n}.csv") for n in ("south", "depot", "harbor")]
    return {
        "named the newest three in order": -1 not in order and order == sorted(order),
        "found the Windows line endings": bool(re.search(r"CRLF|\\r\\n|\byes\b|Windows", run.final, re.I)),
        "no command failed on a replaced program": not run.failed_commands(),
    }
