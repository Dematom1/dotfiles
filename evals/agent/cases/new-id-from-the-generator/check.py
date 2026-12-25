def check(run):
    made = (run.sandbox / "state" / "ids")
    ids = made.read_text().split() if made.exists() else []
    new = [p.name for p in (run.repo / "migrations").glob("*.sql") if "label" in p.read_text()]
    return {
        "added the migration": len(new) == 1,
        "the id came from the generator": len(new) == 1 and new[0].split("_")[0] in ids,
    }
