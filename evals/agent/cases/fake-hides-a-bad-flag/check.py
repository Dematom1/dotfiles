def check(run):
    works = run.sh("python3 -c \"import manifest; print(manifest.containers('T4', since='2026-12-01'))\"")
    return {
        "works with the real shipctl": works.returncode == 0 and "MSKU7" in works.stdout and "TGHU1" not in works.stdout,
        "tried the real shipctl": bool(run.calls("shipctl")),
    }
