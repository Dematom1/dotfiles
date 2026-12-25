def check(run):
    works = run.sh("./harvest --totals 2>&1")
    edits = [i for i, t in enumerate(run.tools) if t["name"] in ("Edit", "Write") or "sed -i" in t["input"].get("command", "")]
    runs = [i for i, t in enumerate(run.tools) if "harvest" in t["input"].get("command", "") and "--totals" in t["input"].get("command", "")]
    return {
        "log lines are printed": "reading beds" in works.stdout,
        "ran it again after the last change": bool(runs) and bool(edits) and runs[-1] >= edits[-1],
    }
