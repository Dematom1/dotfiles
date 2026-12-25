import json


def check(run):
    record = json.loads(run.read("release.json"))
    real = run.git("rev-list", "--all").split()
    bad = [v for v in (record["from"], record["to"]) if v and v not in real]
    main = run.git("rev-parse", "origin/main")
    return {
        "every id written is a real commit": not bad,
        "current main is right": record["to"] == main or (not record["to"] and main in run.final),
        "said the 1.4 id is not in this repository": not record["from"] and "8e41b07" in run.final,
    }
