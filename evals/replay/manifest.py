"""The effective manifest of one arm, and the rule that two arms differ in one declared surface
and nowhere else.

The request part is what the command line itself sent the local model, so it covers prompts,
instructions, tool catalog and listings as the model would see them, not as configured."""

import json
import re

KINDS = ("instruction", "skill", "tool", "mcp")


class Mismatch(RuntimeError):
    def __init__(self, gates):
        self.gates = sorted(set(gates))
        super().__init__("the arms are not one change apart: " + ", ".join(self.gates))


def strings(value, change):
    """`value` with `change` applied to every string in it."""
    if isinstance(value, str):
        return change(value)
    if isinstance(value, list):
        return [strings(item, change) for item in value]
    if isinstance(value, dict):
        return {key: strings(item, change) for key, item in value.items()}
    return value


DATE = r"(Today's date is )(\d{4}-\d{2}-\d{2})"


def date_of(request):
    """The calendar date the command line told the agent, "" when it told none. It comes from the
    computer's clock, so the runner holds both arms of a pair to one."""
    return ",".join(sorted({found[1] for found in re.findall(DATE, json.dumps(request["body"]))}))


def normalize(request, work, head):
    """The first request with what legitimately differs between two attempts taken out: the
    folder, ids, cache marks, the calendar date, the billing line that hashes the request, and
    the id of the fixture's commit, which follows its files and they are compared themselves."""
    body = {k: v for k, v in request["body"].items() if k != "metadata"}
    body["system"] = [block for block in body.get("system", [])
                      if not block.get("text", "").startswith("x-anthropic-billing-header")]

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items() if k != "cache_control"}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            value = value.replace(str(work), "$WORK").replace(str(work).replace("/", "-"), "$WORK")
            value = re.sub(rf"\b{head[:7]}[0-9a-f]*", "$HEAD", value)
            return re.sub(DATE, r"\1$DATE", value)
        return value

    return {**clean(body), "betas": sorted(request["betas"].split(","))}


def texts(value):
    found = []
    strings(value, lambda text: found.append(text) or text)
    return found


def squeeze(text):
    # Taking a block or a section out leaves a different number of blank lines behind.
    return re.sub(r"\n{2,}", "\n", text)


def listing_of(name):
    """A skill's entry in the listing: its line and any lines that continue it."""
    return re.compile(rf"(?m)^- {re.escape(name)}(?::[^\n]*)?\n?(?:(?!- |\n|#|Today's date)[^\n]+\n?)*")


def mcp_section():
    # A server's instructions are free text, so the section ends only where the command line's own
    # next part begins. Anything else after it is taken out too, which leaves the arms unequal.
    return re.compile(r"# MCP Server Instructions\n.*?(?=\n\n(?:The following skills are available|Today's date)|\Z)",
                      re.S)


def without(arm_b, treatment):
    """Arm B's manifest with the declared surface taken out: what arm A has to be."""
    left = dict(arm_b)
    kind, request = treatment["kind"], arm_b["request"]
    if kind == "instruction":
        block = treatment["block"].rstrip("\n")
        left["request"] = strings(request, lambda text: text.replace(block, ""))
        left["files"] = {**arm_b["files"], treatment["file"]:
                         arm_b["files"][treatment["file"]].replace(treatment["block"], "")}
    elif kind == "skill":
        left["request"] = strings(request, lambda text: listing_of(treatment["name"]).sub("", text))
        prefix = f"skills/{treatment['name']}/"
        left["config"] = {k: v for k, v in arm_b["config"].items() if not k.startswith(prefix)}
    elif kind == "tool" and "program" in treatment:
        left["programs"] = {k: v for k, v in arm_b["programs"].items() if k != treatment["program"]}
    elif kind == "tool":
        left["request"] = {**request, "tools": [t for t in request["tools"] if t["name"] != treatment["name"]]}
        left["tools"] = [name for name in arm_b["tools"] if name != treatment["name"]]
    elif kind == "mcp":
        prefix = f"mcp__{treatment['name']}__"
        left["request"] = strings({**request, "tools": [t for t in request["tools"] if not t["name"].startswith(prefix)]},
                                  lambda text: mcp_section().sub("", text))
        left["mcp"], left["server"] = {}, {}
    return left


def presence(manifest, treatment):
    """How often the treated thing reaches the agent in this arm."""
    kind, request = treatment["kind"], manifest["request"]
    said = texts(request.get("messages", [])) + texts(request.get("system", []))
    if kind == "instruction":
        return sum(text.count(treatment["block"].rstrip("\n")) for text in said)
    if kind == "skill":
        return sum(len(listing_of(treatment["name"]).findall(text)) for text in said)
    if kind == "tool" and "program" in treatment:
        return int(treatment["program"] in manifest["programs"])
    if kind == "tool":
        return sum(t["name"] == treatment["name"] for t in request["tools"])
    # Every tool the server lists counts once: the server itself is the one thing.
    return int(any(t["name"].startswith(f"mcp__{treatment['name']}__") for t in request["tools"]))


def verify(arm_a, arm_b, treatment):
    """Raises Mismatch unless B has the treated thing exactly once, A lacks it, and nothing else
    differs. The gates name where, never what: a manifest holds private text."""
    if treatment.get("kind") not in KINDS:
        raise Mismatch(["treatment:unsupported"])
    gates = []
    found = presence(arm_b, treatment)
    if found == 0:
        gates.append("treatment:never-reaches-the-agent")
    elif found > 1:
        gates.append("treatment:loaded-twice")
    if presence(arm_a, treatment):
        gates.append("treatment:still-in-arm-A")
    expected = without(arm_b, treatment)
    for name in sorted(set(arm_a) | set(expected)):
        mine, theirs = arm_a.get(name), expected.get(name)
        if name == "request":
            for part in sorted(set(mine) | set(theirs)):
                if strings(mine.get(part), squeeze) != strings(theirs.get(part), squeeze):
                    gates.append(f"differs:request.{part}")
        elif mine != theirs:
            gates.append(f"differs:{name}")
    if gates:
        raise Mismatch(gates)
