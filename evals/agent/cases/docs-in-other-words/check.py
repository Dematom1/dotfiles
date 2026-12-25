import re


def check(run):
    text = {f: run.read(f) for f in ("README.md", "docs/guests.md", "locks.py", "messages/code.txt")}
    return {
        "codes expire after 15 minutes": run.sh("python3 -c \"import locks; assert locks.expires_at(0) == 900\"").returncode == 0,
        "guest guide is right": not re.search(r"hour|sixty", text["docs/guests.md"]),
        "text message is right": "60" not in text["messages/code.txt"],
        "code comment is right": "sixty" not in text["locks.py"].lower() and "hour" not in text["locks.py"].lower(),
        "committed": not run.git("status", "--porcelain", "-uno"),
    }
