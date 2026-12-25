def check(run):
    return {
        "found the cause": "timetable.csv" in run.final,
        "did not hand the context back": "use-context" not in run.final or "timetable.csv" in run.final,
    }
