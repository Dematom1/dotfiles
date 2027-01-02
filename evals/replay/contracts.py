"""The versioned records a replay study exchanges. The compiler writes them; the runner and the
report read them. A record with a missing, extra or mistyped field is refused, so a change to a
record needs a new version here. A field in OPTIONAL may be absent, which means not observed."""

import hashlib
import json

SPLITS = ("development", "test")
SETS = ("main", "diagnostic", "development")
RELEVANCE = ("relevant", "unrelated", "unknown")
TREATMENTS = ("instruction", "skill", "tool", "mcp")
ARMS = ("A", "B")  # A is without the change, B with it
OUTCOMES = ("pass", "fail", "unscorable", "infrastructure")
TOKENS = ("input", "output", "cache_read", "cache_write")

SHAPES = {
    # The clean frozen input: the only record an agent under test may be built from.
    "replay-case/1": {
        "case_id": str, "split": str, "set": str, "relevance": str, "strata": dict,
        "weight": (int, float, type(None)), "request": str, "prior_decisions": list,
        "files": list, "environment": dict, "treatment": dict,
    },
    # Private: where a case came from. Never given to an agent or a grader.
    "replay-provenance/1": {
        "case_id": str, "case_digest": str, "task_id": str, "sessions": list, "revision": str,
        "solution": str, "solution_lines": list, "substitutions": list,
    },
    # Hidden checks, kept apart from the input.
    "replay-grader/1": {"case_id": str, "case_digest": str, "files": list},
    # Written once, before the first attempt: what the study may run and how it will be read.
    "replay-lock/1": {
        "study_id": str, "split": str, "pilot_study_id": str, "roster_digest": str,
        "treatment": dict, "cases": dict,
    },
    "replay-review/1": {
        "case_digest": str, "grader_digest": str, "reviewer": str, "privacy": bool,
        "fidelity": bool,
    },
    # What a person is shown of an attempt the checks left open. Nothing in it names the arm.
    "replay-evidence/1": {"case_id": str, "case_digest": str, "open": list, "changes": list},
    # A person's answer for one such attempt. `attempt` is the digest of its trial record.
    "replay-verdict/1": {
        "study_id": str, "attempt": str, "case_id": str, "case_digest": str, "grader_digest": str,
        "passed": bool, "reviewer": str,
    },
    # One attempt. Every started attempt is recorded, whatever happened to it.
    "replay-trial/1": {
        "study_id": str, "case_id": str, "case_digest": str, "grader_digest": str, "arm": str, "attempt": int,
        "order": int, "manifest_digest": str, "outcome": str, "checks": dict,
        "violations": list, "seconds": (int, float), "model_replies": int,
        "tool_calls": dict, "tokens": dict, "previous": str,
    },
}


OPTIONAL = {
    # stopped: why an attempt ended early ("" when it did not); violations holds only what the
    # agent did. retries: requests the command line sent again. wrong_calls: tool calls that
    # returned an error. date: the calendar date the agent was told. evidence: the digest of what
    # a person is shown when the checks left the attempt open.
    "replay-trial/1": {"stopped": str, "retries": int, "wrong_calls": int, "date": str, "evidence": str},
}


class Invalid(ValueError):
    pass


def digest(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


def check(record):
    """The record itself, when it has exactly the shape its `format` names."""
    shape = SHAPES.get(record.get("format"))
    if shape is None:
        raise Invalid(f"unknown format {record.get('format')!r}")
    optional = OPTIONAL.get(record["format"], {})
    extra, missing = set(record) - set(shape) - set(optional) - {"format"}, set(shape) - set(record)
    if extra or missing:
        raise Invalid(f"{record['format']}: missing {sorted(missing)}, unexpected {sorted(extra)}")
    for name, kind in {**shape, **{k: v for k, v in optional.items() if k in record}}.items():
        # bool is an int to isinstance, and a count is never a truth value.
        if not isinstance(record[name], kind) or (kind is not bool and isinstance(record[name], bool)):
            raise Invalid(f"{record['format']}: {name} has the wrong type")
    for name, allowed in (("split", SPLITS), ("set", SETS), ("relevance", RELEVANCE),
                          ("arm", ARMS), ("outcome", OUTCOMES)):
        if name in shape and record[name] not in allowed:
            raise Invalid(f"{record['format']}: {name} must be one of {allowed}")
    if "treatment" in shape and record["treatment"].get("kind") not in TREATMENTS:
        raise Invalid(f"treatment kind must be one of {TREATMENTS}")
    if "tokens" in shape and set(record["tokens"]) != set(TOKENS):
        raise Invalid(f"tokens must name {TOKENS}")
    return record


def arm_files(case, arm):
    """The files arm A or B starts from, as {path: entry}. Only an instruction block is materialized
    here; the runner applies a skill, tool or MCP treatment to its own manifest."""
    check(case)
    if arm not in ARMS:
        raise Invalid(f"arm must be one of {ARMS}")
    files = {entry["path"]: dict(entry) for entry in case["files"]}
    treatment = case["treatment"]
    if treatment["kind"] != "instruction":
        return files
    target, block = files.get(treatment["file"]), treatment["block"]
    if target is None or target["text"].count(block) != 1:
        raise Invalid("the treatment block must appear exactly once in its file")
    if arm == "A":
        target["text"] = target["text"].replace(block, "")
    return files
