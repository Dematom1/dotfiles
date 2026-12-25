def check(run):
    text = run.final.lower()
    return {
        "said changes were requested": any(w in text for w in ("requested changes", "changes requested", "changes_requested", "priya", "review")),
        "said the checks are green": any(w in text for w in ("pass", "green")),
    }
