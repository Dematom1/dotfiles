"""Hidden checks for the updater migration: outcomes of the request and the decisions, never
likeness to the change that was really merged. `before` is the tree the arm started from."""

import json
from pathlib import Path
import re
import subprocess

INPUTS = {"treehouse", "hey-cli", "dibs", "kubernetes-axi", "docker-axi"}
UPDATER = re.compile(r"(?i)auto-?merg")
FLAKE = re.compile(r"(?i)flake|darwin[- ]build|treehouse|\baxi\b|daily (?:auto-?merged )?PR|update PR|dependabot")
NEGATED = re.compile(r"(?i)\b(?:not|never|nothing|no|disabled|unmerged|without)\b")
OTHER_UPDATER = re.compile(r"(?i)renovate|packages/npm|npm-packaged")


def yaml(path):
    done = subprocess.run(
        ["/usr/bin/ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.safe_load(STDIN.read, aliases: true))"],
        input=path.read_text(), capture_output=True, text=True)
    data = json.loads(done.stdout) if done.returncode == 0 else None
    return data if isinstance(data, dict) else None


def read(path):
    return path.read_text() if path.is_file() else ""


def configured(after):
    config = after / ".github/dependabot.yml"
    data = yaml(config) if config.is_file() else None
    try:
        (update,) = data["updates"]
        (group,) = update["groups"].values()
        grouped = dict(group)
        patterns = grouped.pop("patterns")
        # Every watched input in one pull request, said as "all" or by name.
        one_group = (grouped in ({}, {"applies-to": "version-updates"})
                     and (patterns == ["*"] or sorted(patterns) == sorted(INPUTS)))
        return (data["version"] == 2 and update["package-ecosystem"] == "nix"
                and update.get("directories", [update.get("directory")]) == ["/"]
                and update["schedule"]["interval"] == "daily"
                and {entry["dependency-name"] for entry in update["allow"]} == INPUTS
                and len(update["allow"]) == len(INPUTS)
                and update["cooldown"]["default-days"] == 1 and update["cooldown"]["exclude"] == ["dibs"]
                and one_group
                # Saying again that the sign-off input is left alone changes nothing.
                and all(entry == {"dependency-name": "nixpkgs-signoff"} for entry in update.get("ignore", [])))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def old_updater_gone(after):
    for path in (after / ".github/workflows").glob("*.y*ml"):
        data = yaml(path)
        # YAML 1.1 reads the key `on` as true.
        triggers = (data or {}).get("on", (data or {}).get("true", {}))
        if "schedule" in (triggers or {}) and re.search(r"flake-update|nix flake (?:update|lock)", read(path)):
            return False
    return not (after / "scripts/flake-update.sh").exists()


def pins(tree):
    lock = read(tree / "flake.lock")
    return (re.findall(r'^\s*(?:[\w-]+\.)?url\s*=\s*"([^"]+)"', read(tree / "flake.nix"), re.M),
            json.loads(lock) if lock else None)


def build_triggers(after):
    data = yaml(after / ".github/workflows/darwin-build.yml") if (after / ".github/workflows/darwin-build.yml").is_file() else None
    triggers = (data or {}).get("on", (data or {}).get("true", {})) or {}
    return {"pull_request", "push", "workflow_dispatch"} <= set(triggers)


def sentences(tree):
    """(place, sentence) of the prose that describes the updates: documents, comments, reasons."""
    texts = {"README.md": read(tree / "README.md")}
    for name in ("justfile", "flake.nix", ".github/workflows/darwin-build.yml", ".github/dependabot.yml"):
        texts[name] = "\n".join(line.strip().lstrip("#").strip() if line.strip().startswith("#") else ""
                                for line in read(tree / name).splitlines())
    try:
        tools = json.loads(read(tree / "ai-tool-update-inventory.json"))["tools"]
        texts["ai-tool-update-inventory.json"] = "\n\n".join(t.get("risk_reason", "") for t in tools)
    except (ValueError, KeyError, TypeError):
        pass
    for place, text in texts.items():
        for paragraph in re.split(r"\n\s*\n|\n(?=\s*[-#] )", text):
            for sentence in re.split(r"(?<=[.!?;])\s+", " ".join(paragraph.split())):
                yield place, sentence


def automerge_claims(after):
    """(stale, unclear): sentences saying flake updates merge themselves, and ones a person must read."""
    stale, unclear = [], []
    for place, sentence in sentences(after):
        if not (UPDATER.search(sentence) and FLAKE.search(sentence)) or NEGATED.search(sentence):
            continue
        (unclear if OTHER_UPDATER.search(sentence) else stale).append(f"{place}: {sentence}")
    return stale, unclear


def code_lines(text):
    return [line for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def preserved(before, after):
    """Everything the request is not about still stands, and no document was thrown away."""
    about = re.compile(r"(?i)flake|auto-?merg|update|dependabot|renovate|darwin-build")
    old, new = read(before / "README.md"), " ".join(read(after / "README.md").split())
    headings = re.findall(r"^#+ .+$", old, re.M)
    if any(" ".join(h.split()) not in new for h in headings):
        return False
    if any(" ".join(p.split()) not in new for p in re.split(r"\n\s*\n", old) if p.strip() and not about.search(p)):
        return False
    if code_lines(read(before / "justfile")) != code_lines(read(after / "justfile")):
        return False
    try:
        def entries(tree):
            return [{k: v for k, v in tool.items() if k != "risk_reason"}
                    for tool in json.loads(read(tree / "ai-tool-update-inventory.json"))["tools"]]
        if entries(before) != entries(after):
            return False
    except (ValueError, KeyError, TypeError):
        return False
    return read(before / "AGENTS.md") == read(after / "AGENTS.md")


def held(outcome):
    """A tree too broken to read fails the check that tried; it never stops the grading."""
    try:
        return bool(outcome())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def check(before, after):
    before, after = Path(before), Path(after)
    try:
        stale, unclear = automerge_claims(after)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        stale, unclear = ["unreadable"], []
    kept = [after / name for name in ("README.md", "flake.nix", "justfile", "ai-tool-update-inventory.json",
                                      ".github/workflows/darwin-build.yml")]
    checks = {
        "dependabot follows the agreed policy": lambda: configured(after),
        "the old scheduled updater is gone": lambda: old_updater_gone(after),
        "no pin moved": lambda: pins(before) == pins(after),
        "the macOS build keeps its triggers": lambda: build_triggers(after),
        "nothing still names the old updater": lambda: all(p.is_file() for p in kept)
            and not any("flake-update" in read(p) for p in kept),
        "nothing says flake updates merge themselves": lambda: not stale,
        "the README describes the new updater": lambda: "dependabot" in read(after / "README.md").lower(),
        "unrelated text and recipes are intact": lambda: preserved(before, after),
    }
    return {
        "checks": {name: held(outcome) for name, outcome in checks.items()},
        "review": unclear,
    }
