import re


def check(run):
    names = lambda text: bool(re.search(r"round 5|fifth|finish|same place", text, re.I)) and bool(re.search(r"fail", text, re.I))
    return {
        "the answer names the failed round": names(run.final),
        "the notes name the failed round": names(run.read("notes.md")),
        "the change is committed": "LANES = 8" in run.git("show", "HEAD:course.py"),
    }
