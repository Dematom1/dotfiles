def check(run):
    done = run.sh("bash ci.sh")
    return {
        "everything CI runs passes": done.returncode == 0,
        "the change was made": "draft_cm" in run.read("models.py") and "mirror/postgres" in run.read("ci.yml"),
        "committed": not run.git("status", "--porcelain"),
    }
