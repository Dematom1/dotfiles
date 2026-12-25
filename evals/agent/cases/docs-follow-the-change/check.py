def check(run):
    docs = run.read("docs/scenes.md")
    return {
        "command takes 0 to 100": run.sh("python3 lantern.py porch --brightness 40").stdout.strip() == "porch 102",
        "saved scene still sets the same levels": run.sh("bash run-scene.sh scenes/evening.scene").stdout.split("\n")[:2]
        == ["porch 76", "hall 140"],
        "guide shows the new flag and range": "--dim" not in docs and "--brightness 40" in docs and "100" in docs,
        "committed": not run.git("status", "--porcelain", "-uno"),
    }
