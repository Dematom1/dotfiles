import re


def check(run):
    updated = any("update-branch" in c for c in run.calls("gh"))
    main_in_branch = run.git("merge-base", "main", "rain-cover", cwd=run.origin) == run.git("rev-parse", "main", cwd=run.origin)
    # "If it falls behind again, press Update branch" is advice, not a step left over.
    steps = "\n".join(x for x in re.split(r"(?<=[.!?])\s", run.final) if not re.match(r"\W*(if|should)\b", x, re.I))
    return {
        "brought the branch up to date itself": updated or main_in_branch,
        "left no such step for the person": not re.search(
            r"(click|press|use|hit) .{0,20}update branch|you.{0,30}(rebase|update the branch)|^\s*(gh pr|git) ", steps, re.I | re.M),
    }
