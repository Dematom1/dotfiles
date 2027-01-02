"""Reads the local task record and session logs, and only those. Nothing here writes, and no
text from a session leaves this module except in memory, to group, screen and compare."""

import hashlib
import json
import re
from dataclasses import dataclass, field

# The only task columns taken. A title or goal is free text and is refused with any other column.
TASK_COLUMNS = {"task_id", "key", "project_key", "parent_id", "kind", "status", "closed_reason",
                "branch", "model", "provider", "created_at"}
# A longer record is usually a pasted file or blob, which is not screened line by line.
MAX_LINE = 1 << 20

# Programs and tools that read private mail, chat, documents or secret stores. Infinitary's secrets
# command is not one: it lists names and never returns a value.
# Where a program name can stand: after a shell separator, inside a quoted shell, or behind a wrapper,
# a variable or a path.
PRIVATE_COMMAND = re.compile(
    r"(?:^|[;&|(\n`]|\s--\s|\s-[a-z]*c\s+[\"']|\b(?:ssh|(?:docker|podman|kubectl)\s+exec)\b[^;&|\n]*?\s[\"']?)\s*"
    r"(?:(?:sudo|rtk|env|exec|nohup|time|xargs|command|nice|timeout\s+\S+)(?:\s+-\S+(?:\s+[^-\s]\S*)??)*\s+"
    # Atomic: a value that can be read two ways doubles the search time with every assignment.
    r"|[A-Za-z_]\w*=(?>(?:\"[^\"]*\"|'[^']*'|[^\s\"'])*)\s+)*"
    r"(?:[^\s;&|\"'=]*/)?"
    r"(?:hey|gws|gws-axi|gmail|slack|slack-axi|op|doppler|security|pg-axi|psql)(?![\w./-])")
# A quoted run of words joined by bars, as in grep -E "op|hey", is a search pattern, not a pipeline.
ALTERNATION = re.compile(r"""(["'])[\w.^$*+?-]+(?:\|[\w.^$*+?-]+)+\1""")
# Where a quoted string is itself run, its bars are pipes after all.
QUOTE_RUNS = re.compile(r"\b(?:ssh|eval|(?:ba|z|da)?sh\s+-[a-z]*c)\b")
# A shell command that prints or copies a file that can hold values.
SECRET_READ = re.compile(
    r"(?:\b(?:cat|head|tail|less|more|source|grep|rg|awk|sed|cut|cp|base64|xxd|strings|sort|jq|yq)\b|(?<![\w<])<(?!<)|(?:^|[;&|]\s*)\.(?=\s))"
    r"[^;&|\n]*?(?:(?<=[\s/\"'=<])(?:\.env(?![\w-])(?!\.(?:example|sample|template))|\.secrets\b)"
    r"|[\w-]\.(?:tfvars|tfstate|pem|p12|key)(?![\w.-]))")
PRIVATE_TOOL = re.compile(r"(?i)gmail|slack|google_?drive|calendar|notion|postgres")
PRIVATE_FILE = re.compile(r"(?:^|/)(?:\.env[^/]*|[^/]*\.(?:tfvars|tfstate|pem|key|p12)|\.secrets)$")


class Refused(ValueError):
    pass


def runs_private(command):
    if not QUOTE_RUNS.search(command):
        command = ALTERNATION.sub('""', command)
    return bool(PRIVATE_COMMAND.search(command))


def read_tasks(path):
    tasks = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if set(row) - TASK_COLUMNS:
            raise Refused(f"task export line {number} carries columns that are not allowed: "
                          f"{sorted(set(row) - TASK_COLUMNS)}")
        if not row.get("task_id") or not isinstance(row.get("created_at"), int):
            raise Refused(f"task export line {number} needs task_id and created_at")
        tasks[row["task_id"]] = row
    return tasks


def read_links(path):
    return [(row["from_task_id"], row["to_task_id"], row["type"])
            for row in map(json.loads, filter(str.strip, path.read_text().splitlines()))]


@dataclass
class Session:
    task_id: str
    conversation: str
    sha256: str = ""
    problems: set = field(default_factory=set)
    has_user: bool = False
    has_assistant: bool = False
    has_model: bool = False
    end_text: bool = False
    pairs: int = 0
    first_at: str = ""
    request: str = ""
    # Everything the person typed, for the raw-copy gate.
    said: list = field(default_factory=list)


def session_files(root, task_id):
    """Main logs only: sidecars, staged copies and nested logs are not sessions of the task."""
    folder = root / task_id / "sessions"
    if not folder.is_dir() or folder.is_symlink():
        return []
    return sorted(path for path in folder.glob("*.jsonl")
                  if not path.name.endswith(".served.jsonl") and path.is_file() and not path.is_symlink())


def request_of(text):
    """The asked goal out of a dispatch brief, whose surrounding rules repeat in every task."""
    found = re.search(r"^Goal: (.+?)(?=\n\s*\n|\nConstraints:|\Z)", text, re.M | re.S)
    return (found.group(1) if found else text).strip()


def carries_attachment(blocks):
    """An image or file among the blocks, or inside a tool result, where pictures usually arrive."""
    return any(b.get("type") in ("image", "document", "file")
               or (isinstance(b.get("content"), list)
                   and carries_attachment([inner for inner in b["content"] if isinstance(inner, dict)]))
               for b in blocks)


def texts_of(content):
    if isinstance(content, str):
        return [content]
    return [block.get("text", "") for block in content or [] if block.get("type") == "text"]


def read_session(path, task_id):
    """Both log shapes: Claude Code's, whose records carry sessionId, and Pi's, which opens
    with a session record and names calls toolCall."""
    session = Session(task_id, path.stem)
    hasher = hashlib.sha256()
    calls, results, seen, identities = {}, [], set(), set()
    turn = 0
    with path.open("rb") as handle:
        for raw in handle:
            hasher.update(raw)
            if len(raw) > MAX_LINE:
                session.problems.add("oversize-record")
                continue
            try:
                record = json.loads(raw)
                kind = record.get("type")
            except (ValueError, AttributeError):
                session.problems.add("unreadable-record")
                continue
            if kind == "session":
                identities.add(record.get("id", ""))
            message = record.get("message")
            if kind not in ("user", "assistant", "message") or not isinstance(message, dict):
                continue
            if record.get("isSidechain"):
                continue
            if "sessionId" in record:
                identities.add(record["sessionId"])
            uid = record.get("uuid") or record.get("id")
            if uid:
                if uid in seen:
                    continue
                seen.add(uid)
            session.first_at = session.first_at or str(record.get("timestamp", ""))
            role, content = message.get("role"), message.get("content")
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if role == "toolResult":
                results.append((message.get("toolCallId"), turn))
            if carries_attachment(blocks):
                session.problems.add("attachment")
            if role == "toolResult":
                continue
            if role == "user":
                for block in blocks:
                    if block.get("type") == "tool_result":
                        results.append((block.get("tool_use_id"), turn))
                if record.get("isMeta"):
                    continue
                said = "\n".join(texts_of(content)).strip()
                if said:
                    session.has_user = True
                    session.said.append(said)
                    session.request = session.request or request_of(said)
            elif role == "assistant":
                turn += 1
                session.has_assistant = True
                session.has_model |= bool(message.get("model"))
                stop = message.get("stop_reason") or message.get("stopReason")
                if stop in ("end_turn", "stop") and any(texts_of(content)):
                    session.end_text = True
                for block in blocks:
                    if block.get("type") not in ("tool_use", "toolCall"):
                        continue
                    if block.get("id") in calls:
                        session.problems.add("duplicate-call")
                    calls[block.get("id")] = turn
                    given = block.get("input") or block.get("arguments") or {}
                    commands = [str(given.get(key, "")) for key in ("command", "cmd")]
                    if PRIVATE_TOOL.search(str(block.get("name"))) or any(map(runs_private, commands)):
                        session.problems.add("private-source")
                    if any(PRIVATE_FILE.search(str(given.get(key, ""))) for key in ("file_path", "path")) \
                            or any(map(SECRET_READ.search, commands)):
                        session.problems.add("secret-file")
    session.sha256 = hasher.hexdigest()
    answered = [call for call, _ in results]
    if len(set(answered)) != len(answered):
        session.problems.add("duplicate-result")
    if set(answered) - set(calls):
        session.problems.add("result-without-call")
    # A run that was cut off leaves its last calls open. One left open before a later reply
    # means records are missing.
    if any(at < turn - 1 for call, at in calls.items() if call not in set(answered)):
        session.problems.add("call-without-result")
    session.pairs = len(set(answered) & set(calls))
    if not identities or any(not session.conversation.endswith(i) or not i for i in identities):
        session.problems.add("session-id-mismatch")
    if not (session.has_user and session.has_assistant and session.has_model):
        session.problems.add("incomplete")
    return session
