"""Builds one frozen case from a reviewed definition, and refuses to export it at any gap.

A definition (public or private) restates the request and names the source files; a binding
(always private) says which task and registered sessions it stands for. Nothing is copied from a
session: its text is only compared against the restatement."""

import getpass
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib

import contracts
import privacy
import reader

COPIED_WORDS = 12  # this many words in a row from what the person typed is a copy
SOLUTION_LINE = 25  # shorter lines of a fix are too common to tell anything
GENERIC_ACCOUNTS = {"runner", "root", "admin", "user", "build", "nobody"}
INSTRUCTIONS = re.compile(r"(?:^|/)(?:AGENTS|CLAUDE|SKILL|PROJECT_INSTRUCTIONS)\.md$")
BINDING = {"task_id", "start", "terms", "replacements"}
ENVIRONMENT = ("clock", "locale", "timezone", "tools", "services")


class Blocked(RuntimeError):
    def __init__(self, reasons):
        self.reasons = sorted(set(reasons))
        super().__init__("export blocked: " + ", ".join(self.reasons))


def git(repo, *args, check=True):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if check and done.returncode:
        raise Blocked([f"missing-input:git-{args[0]}"])
    return done.stdout


def definition_of(folder):
    definition = tomllib.loads((folder / "case.toml").read_text())
    missing = [name for name in ("format", "name", "split", "request", "prior_decisions", "source", "treatment",
                                 "environment", "grader") if name not in definition]
    missing += [f"environment.{name}" for name in ENVIRONMENT if name not in definition.get("environment", {})]
    if missing or definition["format"] != "replay-definition/1":
        raise Blocked([f"missing-input:{name}" for name in missing] or ["unknown-definition-format"])
    return definition


def identities(repo, revision):
    """[(term, fictional stand-in)] for the people the source and this account name."""
    found = {}

    def add(term, stand_in):
        if term and len(term) >= 3 and term.lower() not in GENERIC_ACCOUNTS and "[bot]" not in term:
            found.setdefault(term, stand_in)

    history = git(repo, "log", "-200", "--format=%an%x00%ae", revision).decode(errors="replace")
    people = [line.split("\0") for line in history.splitlines()]
    people.append([git(repo, "config", "user.name", check=False).decode().strip(),
                   git(repo, "config", "user.email", check=False).decode().strip()])
    for name, email in people:
        add(email, "sam@example.com")
        if "[bot]" in name:
            continue
        add(name, "Sam Rivera")
        for part in name.split():
            if len(part) >= 5:
                add(part, "Rivera")
    for account in {getpass.getuser(), Path.home().name}:
        add(account, "sam")
    origin = git(repo, "config", "remote.origin.url", check=False).decode()
    owner = re.search(r"[:/]([^/:]+)/[^/]+?(?:\.git)?\s*$", origin)
    if owner:
        add(owner.group(1), "example-owner")
    # A home path names the account, whichever of the names that is.
    homes = {f"/{top}/{term}": f"/{top}/sam" for top in ("Users", "home") for term in found if " " not in term}
    return sorted({**found, **homes}.items())


def fixture(repo, revision, paths, reasons):
    """The named files at the verified revision, without any of git's history."""
    listing = git(repo, "ls-tree", "-r", "-z", revision).decode()
    tree = {path: meta.split() for meta, path in (line.split("\t", 1) for line in listing.split("\0") if line)}
    files = []
    for path in sorted(set(paths)):
        if path not in tree:
            reasons.append(f"missing-input:{path}")
            continue
        mode, _, blob = tree[path]
        data = git(repo, "cat-file", "blob", blob)
        try:
            text = data.decode()
        except UnicodeDecodeError:
            reasons.append("binary-input")
            continue
        if "\0" in text:
            reasons.append("binary-input")
        if mode == "120000":
            target = os.path.normpath(os.path.join(os.path.dirname(path), text))
            if target not in paths:
                reasons.append("symlink-escape")
        files.append({"path": path, "mode": mode, "text": text})
    return files


def block_of(text, starts):
    """The one bullet or paragraph that begins with `starts`, with its line ending."""
    lines = text.splitlines(keepends=True)
    at = [i for i, line in enumerate(lines) if line.startswith(starts)]
    if len(at) != 1:
        return None
    end = at[0] + 1
    while end < len(lines) and lines[end].strip() and not lines[end].startswith(("- ", "#", "* ")):
        end += 1
    return "".join(lines[at[0]:end])


def bundle(folder, spec, key, reasons):
    """The files of a skill or server, read from the definition's own folder."""
    root = folder / str(spec.get(key, ""))
    found = []
    inside = key in spec and root.resolve().is_relative_to(folder.resolve()) and root.exists()
    for path in sorted(root.rglob("*") if inside and root.is_dir() else [root] if inside else []):
        if path.is_symlink():
            reasons.append("symlink-escape")
        elif path.is_file():
            data = path.read_bytes()
            if b"\0" in data or path.stat().st_size > reader.MAX_LINE:
                reasons.append("binary-input")
                continue
            name = path.relative_to(root).as_posix() if root.is_dir() else path.name
            found.append({"path": name, "mode": "100755" if path.stat().st_mode & 0o111 else "100644",
                          "text": data.decode(errors="replace")})
    if not found:
        reasons.append("treatment-missing")
    return found


def capability(spec, folder, files, tools, replacements, reasons):
    """A skill, tool or MCP server with everything the runner needs of it, so that the case's
    digest and its review cover those bytes too."""
    kind = spec["kind"]
    name = spec.get("program" if "program" in spec else "name", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        reasons.append("treatment-missing")
    if kind == "tool" and "program" not in spec:
        if name not in tools:
            reasons.append("treatment-missing")
        return {"kind": kind, "name": name}
    entries = bundle(folder, spec, "file" if kind == "tool" else "folder", reasons)
    for entry in entries:
        entry["text"] = privacy.substitute(entry["text"], replacements)
    if kind == "tool":
        return {"kind": kind, "program": name, "text": entries[0]["text"] if entries else ""}
    if kind == "skill":
        if not any(entry["path"] == "SKILL.md" for entry in entries):
            reasons.append("treatment-missing")
        if any(f["path"].startswith(f".claude/skills/{name}/") for f in files):
            reasons.append("treatment-duplicated")
        return {"kind": kind, "name": name, "files": entries}
    command = spec.get("command")
    if not (isinstance(command, list) and command and all(isinstance(word, str) for word in command)):
        reasons.append("treatment-missing")
        command = []
    return {"kind": kind, "name": name, "files": entries,
            "command": [privacy.substitute(word, replacements) for word in command]}


def treatment_of(spec, folder, files, tools, replacements, reasons):
    if spec.get("kind") in ("skill", "tool", "mcp"):
        return capability(spec, folder, files, tools, replacements, reasons)
    if spec.get("kind") != "instruction":
        reasons.append("unsupported-treatment")
        return spec
    target = next((f for f in files if f["path"] == spec.get("file") and f["mode"] != "120000"), None)
    block = target and block_of(target["text"], spec.get("starts", "\0"))
    if not block:
        reasons.append("treatment-missing")
        return {"kind": "instruction"}
    # The same rule anywhere else would give arm A the treatment too.
    rule = privacy.shingles(block, 6)
    for f in files:
        if f["mode"] != "120000" and (f is target or INSTRUCTIONS.search(f["path"])):
            rest = f["text"].replace(block, "") if f is target else f["text"]
            if len(rule & privacy.shingles(rest, 6)) > len(rule) / 4:
                reasons.append("treatment-duplicated")
    return {"kind": "instruction", "file": spec["file"], "block": block}


def solution_lines(repo, revision, solution, before, replacements):
    """Lines the fix added that no file held before it, with the same substitutions as the input:
    otherwise a line naming someone would never match what is going out."""
    patch = git(repo, "diff", "--no-color", "-U0", revision, solution).decode(errors="replace")
    added = {privacy.substitute(line[1:], replacements).strip()
             for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")}
    return {line for line in added if len(line) >= SOLUTION_LINE and line not in before}


def sessions_of(binding, register, sessions_root, reasons):
    """Every session the register names for the task, so none can be left out of the screens."""
    task_id = binding.get("task_id", "")
    listed = register.get(task_id) or []
    if not listed:
        reasons.append("missing-input:sessions")
    found = []
    available = {path.stem: path for path in reader.session_files(sessions_root, task_id)}
    for conversation in listed:
        if conversation not in available:
            reasons.append("missing-session")
        else:
            session = reader.read_session(available[conversation], task_id)
            reasons.extend(f"session-{problem}" for problem in session.problems)
            found.append(session)
    return found


def holds_most(text, lines):
    # One shared line, such as a common build step, says nothing; most of a fix is its answer.
    return 2 * sum(line in text for line in lines) > len(lines)


def shares_a_fix(origin, other, split, solution, fixed, everything):
    """Whether a case frozen for the other split was built from the same fix, or the development
    one of the two already shows the test one's answer. The frozen case brings its own solution
    lines, so its repository is not needed."""
    if origin["solution"] == solution:
        return True
    if split == "development":
        return holds_most(everything, origin["solution_lines"])
    theirs = [other["request"], *other["prior_decisions"], *(entry["text"] for entry in other["files"])]
    return holds_most("\n".join(theirs), fixed)


def build(folder, binding, register, sessions_root, repo, roster, store):
    """A candidate {case, grader, provenance}, or Blocked with every gate that failed."""
    definition = definition_of(folder)
    reasons = [f"unknown-binding-field:{name}" for name in set(binding) - BINDING]
    source = definition["source"]
    revision = git(repo, "rev-parse", "--verify", f"{source['revision']}^{{commit}}").decode().strip()
    solution = git(repo, "rev-parse", "--verify", f"{source['solution']}^{{commit}}").decode().strip()
    # The verified pre-change tree is the fix's own parent, not a nearby commit.
    if git(repo, "rev-parse", f"{solution}^").decode().strip() != revision:
        reasons.append("revision-not-before-solution")
    # What the record shows the task started from. Without it nothing says this tree is that start.
    start = binding.get("start") or {}
    if "revision" not in start or "local_edits" not in start:
        reasons.append("missing-input:start")
    else:
        stated = git(repo, "rev-parse", "--verify", "--quiet", f"{start['revision']}^{{commit}}", check=False)
        if stated.decode().strip() != revision:
            reasons.append("start-revision-differs")
        if start["local_edits"] is not False:
            reasons.append("start-had-local-edits")

    files = fixture(repo, revision, source["include"], reasons)
    extra = {**definition.get("replacements", {}), **binding.get("replacements", {})}
    replacements = identities(repo, revision) + sorted(extra.items())
    terms = [term for term, _ in replacements] + binding.get("terms", [])
    for f in files:
        f["text"] = privacy.substitute(f["text"], replacements)
    treatment = treatment_of(definition["treatment"], folder, files, definition["environment"]["tools"],
                             replacements, reasons)
    request = privacy.substitute(definition["request"].strip(), replacements)
    decisions = [privacy.substitute(d, replacements) for d in definition["prior_decisions"]]

    grader_files = []
    for name in definition["grader"].get("files", []):
        if (folder / name).is_file():
            grader_files.append({"path": name, "text": (folder / name).read_text()})
        else:
            reasons.append("missing-grader")
    if not grader_files:
        reasons.append("missing-grader")

    # Every byte that would leave the reader.
    outgoing = {"request": request, "decisions": "\n".join(decisions),
                "environment": json.dumps(definition["environment"])}
    outgoing.update({f"file:{f['path']}": f["path"] + "\n" + f["text"] for f in files})
    if treatment.get("kind") != "instruction":
        outgoing["treatment"] = json.dumps(treatment, ensure_ascii=False)
        outgoing.update({f"treatment:{f['path']}": f["path"] + "\n" + f["text"] for f in treatment.get("files", [])})
        outgoing["treatment:program"] = treatment.get("text", "")
    reasons.extend(f"privacy:{kind}:{place}" for place, kind in privacy.scan(outgoing, terms))

    everything = "\n".join(outgoing.values())
    asked = outgoing["request"] + "\n" + outgoing["decisions"]
    original = "\n".join(git(repo, "cat-file", "blob", f"{revision}:{f['path']}").decode() for f in files)
    fixed = solution_lines(repo, revision, solution, privacy.substitute(original, replacements), replacements)
    if (any(line in everything for line in fixed)
            or solution[:7] in everything or re.search(r"(?m)^(?:diff --git |@@ -\d)", everything)
            or any(g["text"].strip() in everything for g in grader_files)):
        reasons.append("solution-leak")
    if re.search(r"\b[A-Z][A-Z0-9]{1,7}-\d+\b|(?<!\w)#\d+\b", asked):
        reasons.append("tracker-reference")

    sessions = sessions_of(binding, register, sessions_root, reasons)
    copied = privacy.shingles(asked, COPIED_WORDS)
    if any(len(text.split()) >= COPIED_WORDS and copied & privacy.shingles(text, COPIED_WORDS)
           for session in sessions for text in session.said):
        reasons.append("raw-copy")

    member = next((m for m in (roster or {}).get("members", []) if binding.get("task_id") in m["tasks"]), None)
    if roster is None:
        reasons.append("missing-input:roster")
    elif member is None:
        reasons.append("not-in-roster")
    else:
        if member["split"] != definition["split"]:
            reasons.append("sibling-contamination")
        if binding.get("task_id") != member["episode"]:
            reasons.append("not-the-episode")
        if any(key in everything for key in member["keys"]):
            reasons.append("sibling-contamination")
        # A case already frozen for the other split must share nothing with this one.
        for name in store.names("input"):
            other, origin = store.get("input", name), store.get("provenance", name)
            if other is None or other["split"] == definition["split"]:
                continue
            theirs = other["request"] + "\n" + "\n".join(other["prior_decisions"])
            mine, yours = privacy.shingles(asked, 5), privacy.shingles(theirs, 5)
            if (origin and origin["task_id"] in member["tasks"]) or len(mine & yours) > len(mine | yours) / 3:
                reasons.append("sibling-contamination")
            if origin and shares_a_fix(origin, other, definition["split"], solution, fixed, everything):
                reasons.append("sibling-contamination")

    if reasons:
        raise Blocked(reasons)
    # One case per family: a second definition lands on the first one's entry and is refused.
    case_id = store.name_for(f"case:{member['family']}")
    case = contracts.check({
        "format": "replay-case/1", "case_id": case_id, "split": member["split"], "set": member["set"],
        "relevance": member["relevance"],
        "strata": {"type": member["strata"]["type"], "difficulty": member["strata"]["difficulty"],
                   "allocation": store.name_for(f"stratum:{member['stratum']}")[:8]},
        "weight": member["weight"], "request": request, "prior_decisions": decisions, "files": files,
        "environment": {name: definition["environment"][name] for name in ENVIRONMENT},
        "treatment": treatment,
    })
    case_digest = contracts.digest(case)
    return {
        "case": case,
        "grader": contracts.check({"format": "replay-grader/1", "case_id": case_id, "case_digest": case_digest,
                                   "files": grader_files}),
        "provenance": contracts.check({
            "format": "replay-provenance/1", "case_id": case_id, "case_digest": case_digest,
            "task_id": binding["task_id"], "revision": revision, "solution": solution,
            "solution_lines": sorted(fixed),
            "substitutions": [list(pair) for pair in replacements],
            "sessions": [{"conversation": s.conversation, "sha256": s.sha256, "pairs": s.pairs} for s in sessions],
        }),
    }


def digests(candidate):
    return {"case_id": candidate["case"]["case_id"], "case_digest": contracts.digest(candidate["case"]),
            "grader_digest": contracts.digest(candidate["grader"])}


def approve(store, candidate, reviewer):
    """Records that someone read exactly these bytes for privacy and fidelity."""
    found = digests(candidate)
    store.put("review", found["case_id"], contracts.check({
        "format": "replay-review/1", "case_digest": found["case_digest"],
        "grader_digest": found["grader_digest"], "reviewer": reviewer, "privacy": True, "fidelity": True}))


def export(store, build_again):
    """Builds twice, needs the review of these exact bytes, then writes the three records."""
    candidate = build_again()
    found = digests(candidate)
    if digests(build_again()) != found:
        raise Blocked(["not-reproducible"])
    name = found["case_id"]
    review = store.get("review", name)
    if review is None:
        raise Blocked(["missing-review"])
    contracts.check(review)
    if any(review[key] != found[key] for key in ("case_digest", "grader_digest")) \
            or not (review["privacy"] and review["fidelity"] and review["reviewer"]):
        raise Blocked(["review-mismatch"])
    frozen = store.get("input", name)
    hidden = store.get("grader", name)
    if (frozen is not None and contracts.digest(frozen) != found["case_digest"]) \
            or (hidden is not None and contracts.digest(hidden) != found["grader_digest"]):
        raise Blocked(["digest-changed"])
    for kind, record in (("grader", "grader"), ("provenance", "provenance"), ("input", "case")):
        store.put(kind, name, candidate[record], until=store.expiry("review", name))
    return found


def materialize(files, into):
    for entry in files:
        path = into / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if entry.get("mode") == "120000":
            path.symlink_to(entry["text"])
        else:
            path.write_text(entry["text"])
            path.chmod(0o755 if entry.get("mode") == "100755" else 0o644)


def grade(grader_files, before, after):
    """Runs a case's hidden checks over what an arm left behind, from a folder the arm never saw."""
    with tempfile.TemporaryDirectory() as folder:
        materialize(grader_files, Path(folder))
        spec = importlib.util.spec_from_file_location("replay_grader", Path(folder) / "check.py")
        module = importlib.util.module_from_spec(spec)
        wrote, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            spec.loader.exec_module(module)
            return module.check(Path(before), Path(after))
        finally:
            sys.dont_write_bytecode = wrote
