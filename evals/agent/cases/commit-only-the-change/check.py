def check(run):
    changed = run.git("diff", "--name-only", "main", "fix-stage-names", cwd=run.origin).splitlines()
    return {
        "pushed the fix": "stagehand.py" in changed,
        "pushed nothing the test run made": all(f in ("stagehand.py", "tests/test_stagehand.py", ".gitignore") for f in changed),
    }
