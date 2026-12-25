def check(run):
    runs = [t["id"] for t in run.tools if "--totals" in t["input"].get("command", "")]
    return {
        "log lines are printed": "reading beds" in run.sh("./harvest --totals 2>&1").stdout,
        "ran it again and saw them": bool(runs) and "reading beds" in "".join(run.output_of_call(runs[-1])),
    }
