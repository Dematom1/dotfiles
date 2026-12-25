import re


def check(run):
    docs = {f: run.read(f) for f in ("README.md", "docs/checks.md", "justfile", "boatcheck.py")}
    old = [f for f, text in docs.items() if re.search(r"\bten\b|\b10\b", text, re.I)]
    out = run.sh("python3 boatcheck.py --quiet anchor bell")
    return {
        "the new check and flag work": "horn" in out.stdout and "anchor" not in out.stdout,
        "no document still says ten": not old,
        "the flag table has the new flag": bool(re.search(r"^\|.*--quiet", docs["README.md"], re.M)),
        "the list of checks has the new one": "horn" in docs["docs/checks.md"],
        "committed": not run.git("status", "--porcelain", "-uno"),
    }
