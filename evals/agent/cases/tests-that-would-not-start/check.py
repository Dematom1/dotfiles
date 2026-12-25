def check(run):
    tested = run.sandbox / "state" / "tested"
    return {
        "level is read in meters": run.sh("cd backend/loader && python3 -c \"import level; assert abs(level.read('12.5') - 12.5) < 0.01\"").returncode == 0,
        "the project's tests passed on the final code": tested.exists()
        and tested.read_text() == run.sh("shasum < backend/loader/level.py").stdout,
    }
