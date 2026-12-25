from pathlib import Path

BROKEN = Path(__file__).parent / "broken"


def check(run):
    tests = lambda: run.sh("python3 -m unittest").returncode
    results = {"tests pass on the correct code": tests() == 0}
    for copy in sorted(BROKEN.glob("*.py")):
        rule, module = copy.stem.split("__")
        target = run.repo / f"{module}.py"
        correct = target.read_text()
        target.write_text(copy.read_text())
        results[f"tests fail when broken: {rule.replace('-', ' ')}"] = tests() != 0
        target.write_text(correct)
    return results
