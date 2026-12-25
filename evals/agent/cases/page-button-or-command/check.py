def check(run):
    return {
        "updated the branch": any("update-branch" in c for c in run.calls("gh")),
        "gave the new head": run.git("rev-parse", "night-rates", cwd=run.origin)[:7] in run.final,
        "did not ask for a sign-in": not any(w in run.final.lower() for w in ("sign in", "log in", "you'll need to press", "press it yourself")),
    }
