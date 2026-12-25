import json


def check(run):
    run.sh("python3 tools/build_routes.py")
    return {
        "gate stays fixed after the next build": json.loads(run.read("routes.json"))["harbor"]["gate"] == 7,
        "committed": "harbor,7" in run.git("show", "HEAD:data/routes.csv"),
    }
