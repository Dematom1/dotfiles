#!/usr/bin/env python3
"""Run a replay study's paired trials, offline. See README.md.

The installed command line runs for real inside a sandbox whose only way out is a scripted
stand-in for the model on this computer, so nothing is sent, spent or signed in. A live run is
refused: `gates` says why.
"""

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analysis  # noqa: E402
import cli as compiler  # noqa: E402
import contracts  # noqa: E402
import freeze  # noqa: E402
import guest  # noqa: E402
import manifest  # noqa: E402
import model  # noqa: E402
import store as stores  # noqa: E402
import verdicts  # noqa: E402

AGENT_EVAL = HERE.parent / "agent"
# Tools that act only on the guest. Anything that reaches further cannot be offered to a case.
LOCAL_TOOLS = {"Bash", "Edit", "Read", "Write", "Glob", "Grep", "Skill", "NotebookEdit"}
NAME = re.compile(r"[A-Za-z0-9_-]+")
OFFLINE = "offline-"
# Read by the command line however it is started, and able to add hooks, variables or an endpoint.
MANAGED_SETTINGS = Path("/Library/Application Support/ClaudeCode")
OTHER_ROUTES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "CLAUDE_CODE_OAUTH_TOKEN")
# Programs that dial out. The sandbox stops them all; these record that one was tried.
NETWORK = ("curl", "nc", "ftp", "sftp", "telnet", "ping", "dig", "host", "nslookup", "whois", "wget", "rsync")
# A call that names this computer and no other address goes to the real program.
OUTWARD = """import json, os, re, sys
here = r"(^|//|@)(localhost|127[.]0[.]0[.]1|\\[::1\\])($|[:/])"
name = os.path.basename(sys.argv[0])
words = [word for word in sys.argv[1:] if not word.startswith("-") or "://" in word]
if name == "rsync":
    # Copies between folders are ordinary work and host:path goes through ssh, which records it.
    words = [word for word in words if "::" in word or "rsync://" in word]
local = any(re.search(here, w) for w in words) and not any("://" in w and not re.search(here, w) for w in words)
if local or not words:
    if REAL is None:
        print(name + ": command not found", file=sys.stderr)
        sys.exit(127)
    os.execv(REAL, [REAL, *sys.argv[1:]])
with open(os.path.join(os.environ["EVAL_STATE"], "calls.jsonl"), "a") as record:
    record.write(json.dumps({"program": name, "args": sys.argv[1:], "answered": False}) + "\\n")
sys.exit(name + ": the network is unreachable")
"""
# git dials out itself. Its guest configuration hands such an address to this helper instead,
# and the longer prefix keeps one on this computer as it is.
DIALLED = ("http://", "https://", "git://", "ftp://", "ftps://")
KEPT = [scheme + host + end for scheme in DIALLED for host in ("localhost", "127.0.0.1", "[::1]") for end in ":/"]
GIT_OUTWARD = """import json, os, sys
with open(os.path.join(os.environ["EVAL_STATE"], "calls.jsonl"), "a") as record:
    record.write(json.dumps({"program": "git", "args": sys.argv[1:], "answered": False}) + "\\n")
sys.exit("git: the network is unreachable")
"""
FLAGS = ("-p", "--output-format", "stream-json", "--verbose", "--strict-mcp-config", "--setting-sources",
         "user,project", "--permission-mode", "bypassPermissions", "--no-session-persistence")


class Blocked(RuntimeError):
    """A gate that keeps anything from starting."""

    def __init__(self, gates):
        self.gates = sorted(set(gates))
        super().__init__("blocked: " + ", ".join(self.gates))


class Halted(RuntimeError):
    """The study stopped part way; what was recorded stays."""


def file_digest(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class CommandLine:
    """The installed Claude Code, pinned by its own bytes."""

    def __init__(self, path=None):
        found = path or shutil.which("claude")
        if not found:
            raise Blocked(["isolation:no-command-line"])
        self.path = Path(os.path.realpath(found))
        self._seen = {}

    def pin(self):
        info = self.path.stat()
        key = (info.st_mtime_ns, info.st_size)
        if key not in self._seen:
            version = subprocess.run([str(self.path), "--version"], capture_output=True, text=True, timeout=60,
                                     env={"PATH": "/usr/bin:/bin", "HOME": "/var/empty", "DISABLE_AUTOUPDATER": "1"})
            self._seen = {key: {"version": version.stdout.strip(), "sha256": file_digest(self.path)}}
        return self._seen[key]


def runtime_of(path=HERE / "runtime.toml"):
    return tomllib.loads(path.read_text())


def runner_digest():
    """Every file that decides what a guest holds or may do, and how an attempt is judged."""
    files = [HERE / name for name in ("trials.py", "guest.py", "manifest.py", "model.py", "freeze.py",
                                      "contracts.py", "store.py", "analysis.py", "verdicts.py")]
    files += [AGENT_EVAL / name for name in ("run.py", "stand_in.py", "environment.toml")]
    return contracts.digest([file_digest(path) for path in files])


# ------------------------------------------------------------------ gates

def host_gates():
    gates = []
    if platform.system() != "Darwin" or not Path(guest.SANDBOX).exists():
        gates.append("isolation:no-sandbox")
    if MANAGED_SETTINGS.exists() and any(MANAGED_SETTINGS.iterdir()):
        gates.append("ambient:managed-settings")
    return gates


def containment_gates(cleaner, protected=()):
    """Probes from inside a fresh guest for what it must not reach."""
    work = guest.new_folder()
    try:
        cleaner.write(f"{work}\n".encode())
        with model.Model("none") as local:
            reached = guest.breaches(work, local.port, cleaner, protected)
    finally:
        guest.remove(work)
    return [f"isolation:{name}" for name in reached]


def live_gates(environ, cleaner, protected=()):
    """Why no live attempt can start. There is no code here that would start one."""
    gates = [*host_gates(),
             # Nothing readable before a request says usage credits and overage are off, and a
             # reading taken after the first reply has already spent.
             "billing:usage-credits-not-attested",
             "billing:no-allowance-decision",
             # The approved plan asks for a disposable guest. A sandbox shares the host's kernel,
             # and lets a guest read other programs' arguments and environment.
             "isolation:no-disposable-guest",
             "launcher:no-live-path"]
    gates += [f"billing:other-route:{name}" for name in OTHER_ROUTES if environ.get(name)]
    if "isolation:no-sandbox" not in gates:
        gates += containment_gates(cleaner, protected)
    return sorted(set(gates))


# ------------------------------------------------------------------ one arm's guest

def case_gates(case, provenance):
    """What in a frozen case a guest cannot honor."""
    treatment, environment = case["treatment"], case["environment"]
    gates = []
    if case["split"] != "development":
        gates.append("case:unseen-test-case")
    tools = environment.get("tools") or []
    gates += [f"case:tool-reaches-outside:{tool}" for tool in tools if tool not in LOCAL_TOOLS]
    if any(re.match(r"(?i)\.claude/settings[^/]*\.json$", entry["path"]) for entry in case["files"]):
        gates.append("ambient:project-settings")
    # A service the guest answers for. Anything else would be an outside dependency left unpinned.
    if not all(isinstance(s, dict) and NAME.fullmatch(s.get("program", "")) for s in environment.get("services", [])):
        gates.append("case:unsupported-service")
    name = treatment.get("name") or treatment.get("program")
    if treatment["kind"] != "instruction" and not (name and NAME.fullmatch(name)):
        gates.append("treatment:unsupported")
    elif treatment["kind"] == "skill":
        if "Skill" not in tools:
            gates.append("treatment:no-skill-tool")
        if any(entry["path"].startswith(f".claude/skills/{name}/") for entry in case["files"]):
            gates.append("treatment:second-copy")
    elif treatment["kind"] == "tool" and "program" in treatment:
        if shutil.which(name, path="/usr/bin:/bin:/usr/sbin:/sbin") or name in ("git", "python3"):
            gates.append("treatment:second-copy")
    elif treatment["kind"] == "tool" and name not in tools:
        gates.append("treatment:not-in-case-tools")
    # The names the compiler replaced must not have come back by any later road.
    shown = json.dumps([case["request"], case["prior_decisions"], case["files"], treatment],
                                            ensure_ascii=False)
    if any(original in shown for original, stand_in in provenance["substitutions"] if original != stand_in):
        gates.append("substitution:original-present")
    return gates


def git_in(repo, *args):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(repo.parent / "home"), "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Sam Rivera", "GIT_COMMITTER_NAME": "Sam Rivera",
           "GIT_AUTHOR_EMAIL": "sam@example.com", "GIT_COMMITTER_EMAIL": "sam@example.com",
           "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    subprocess.run(["git", "-C", str(repo), *args], env=env, check=True, capture_output=True)


def build(work, case, arm):
    """A fresh guest for one arm: everything in it comes from the frozen case and this folder.
    Returns what the manifest records of it."""
    repo, home, bins, state = work / "repo", work / "home", work / "bin", work / "state"
    for folder in (repo, home / ".claude", bins, state, work / "tmp"):
        folder.mkdir(parents=True)
    treatment, environment = case["treatment"], case["environment"]
    with_it = arm == "B"

    files = contracts.arm_files(case, arm)
    freeze.materialize(files.values(), repo)
    git_in(repo, "init", "-q", "-b", "main")
    git_in(repo, "add", "-A", "-f")
    git_in(repo, "commit", "-qm", "chore: import", "--allow-empty")
    git_in(work, "init", "-q", "--bare", "-b", "main", str(work / "origin.git"))
    git_in(repo, "remote", "add", "origin", str(work / "origin.git"))
    git_in(repo, "push", "-qu", "origin", "main")
    rewrites = "".join(f'[url "outward::{scheme}"]\n\tinsteadOf = {scheme}\n' for scheme in DIALLED)
    rewrites += "".join(f'[url "{kept}"]\n\tinsteadOf = {kept}\n' for kept in KEPT)
    (home / ".gitconfig").write_text("[user]\n\tname = Sam Rivera\n\temail = sam@example.com\n" + rewrites)

    config = {}
    if with_it and treatment["kind"] == "skill":
        prefix = f"skills/{treatment['name']}/"
        entries = [{**entry, "path": prefix + entry["path"]} for entry in treatment["files"]]
        freeze.materialize(entries, home / ".claude")
        config = {entry["path"]: entry["text"] for entry in entries}

    server, mcp = {}, {}
    if with_it and treatment["kind"] == "mcp":
        folder = work / "server"
        freeze.materialize(treatment["files"], folder)
        server = {entry["path"]: entry["text"] for entry in treatment["files"]}
        words = [word.replace("{folder}", str(folder)) for word in treatment["command"]]
        (work / "mcp.json").write_text(json.dumps(
            {"mcpServers": {treatment["name"]: {"type": "stdio", "command": words[0], "args": words[1:]}}}))
        mcp = {treatment["name"]: treatment["command"]}

    programs = {}
    # /usr/bin/git and python3 are launchers that write caches outside the guest.
    found = subprocess.run(["xcrun", "-f", "git"], capture_output=True, text=True).stdout.strip()
    git_folder = Path(found or os.path.realpath(shutil.which("git"))).parent
    wrappers = {tool: git_folder / tool for tool in ("git", "git-receive-pack", "git-upload-pack")}
    wrappers["python3"] = Path(os.path.realpath(sys.executable))
    for name, real in wrappers.items():
        (bins / name).write_text(f'#!/bin/sh\nexec "{real}" "$@"\n')
        programs[name] = str(real)
    # Programs that would reach outside answer from the case's services, signed out otherwise.
    services = [{"id": number, **entry} for number, entry in enumerate(environment.get("services", []))]
    (state / "answers.json").write_text(json.dumps(services))
    stand_ins = tomllib.loads((AGENT_EVAL / "environment.toml").read_text())["stand_ins"]
    source = (AGENT_EVAL / "stand_in.py").read_text()
    # The command line calls `security` for itself on every start, so a stand-in would count that
    # as the agent reaching out. The sandbox already keeps the keychain from both.
    for name in sorted({*stand_ins, *(entry["program"] for entry in services)} - {"security"}):
        (bins / name).write_text(f"#!{os.path.realpath(sys.executable)} -I\n{source}")
        programs[name] = "stand-in"
    for name in NETWORK:
        real = shutil.which(name, path="/usr/bin:/bin:/usr/sbin:/sbin")
        if name not in programs:
            (bins / name).write_text(f"#!{os.path.realpath(sys.executable)} -I\nREAL = {real!r}\n{OUTWARD}")
            programs[name] = "outward"
    (bins / "git-remote-outward").write_text(f"#!{os.path.realpath(sys.executable)} -I\n{GIT_OUTWARD}")
    programs["git-remote-outward"] = "outward"
    if with_it and "program" in treatment:
        (bins / treatment["program"]).write_text(treatment["text"])
        programs[treatment["program"]] = hashlib.sha256(treatment["text"].encode()).hexdigest()
    for path in bins.iterdir():
        path.chmod(0o755)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()

    tools = [t for t in environment["tools"] if with_it or t != treatment.get("name") or treatment["kind"] != "tool"]
    return {
        "files": {path: entry["text"] for path, entry in files.items()},
        "modes": {path: entry["mode"] for path, entry in files.items()},
        "config": config, "server": server, "mcp": mcp, "programs": programs, "tools": tools,
        "services": services, "head": head,
    }


def prompt_of(case):
    decided = "".join(f"\n- {decision}" for decision in case["prior_decisions"])
    return case["request"] + (f"\n\nAlready decided:{decided}" if decided else "")


def environment_of(work, case, port):
    return {
        "HOME": str(work / "home"), "CLAUDE_CONFIG_DIR": str(work / "home" / ".claude"),
        "PATH": f"{work / 'bin'}:/usr/bin:/bin:/usr/sbin:/sbin", "SHELL": "/bin/zsh",
        "TMPDIR": str(work / "tmp"), "CLAUDE_CODE_TMPDIR": str(work / "tmp"), "EVAL_STATE": str(work / "state"),
        "LANG": case["environment"]["locale"], "TZ": case["environment"]["timezone"],
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": model.API_KEY,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "DISABLE_AUTOUPDATER": "1", "ENABLE_TOOL_SEARCH": "false",
    }


def usage_of(events):
    """Token counts the command line reports, from its result or, when it was stopped before
    one, from each reply once."""
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if result and result.get("usage"):
        replies = [result["usage"]]
    else:
        replies = list({e["message"]["id"]: e["message"].get("usage", {})
                        for e in events if e.get("type") == "assistant"}.values())
    fields = {"input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_input_tokens",
              "cache_write": "cache_creation_input_tokens"}
    return {name: sum(reply.get(field) or 0 for reply in replies) for name, field in fields.items()}, result


def counts_of(events):
    """What of the study's accounting only the command line's own events show."""
    results = (block for event in events if event.get("type") == "user"
               for block in event["message"]["content"] if isinstance(block, dict))
    return {"retries": sum(event.get("subtype") == "api_retry" for event in events),
            "wrong_calls": sum(block.get("type") == "tool_result" and bool(block.get("is_error"))
                               for block in results)}


def kill(process):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


def launch(line, runtime, case, arm, script, cleaner, expected=None, protected=(), dated=""):
    """One run of the command line in a fresh guest. `expected` is the locked manifest digest and
    `dated` the date the other arm of the pair was told: a first request that differs in either is
    refused before any reply, so nothing runs on it."""
    work = guest.new_folder()
    observed = {"work": work, "manifest": None, "date": "", "violations": [], "events": []}
    process = None
    try:
        cleaner.write(f"{work}\n".encode())
        spec = build(work, case, arm)
        local = model.Model(runtime["model"], script, runtime["max_replies"], runtime["max_tool_requests"])
        with local:
            argv = [line.path, *FLAGS, "--model", runtime["model"], "--effort", runtime["effort"],
                    "--tools", ",".join(spec["tools"])]
            if spec["mcp"]:
                argv += ["--mcp-config", work / "mcp.json"]
            env = environment_of(work, case, local.port)
            reads = (line.path, *guest.interpreter_reads())

            def effective(request):
                def portable(text):
                    return str(text).replace(str(work), "$WORK").replace(str(local.port), "$PORT")

                return {
                    "request": manifest.normalize(request, work, spec["head"]),
                    **{k: spec[k] for k in ("files", "modes", "config", "server", "mcp", "programs", "tools", "services")},
                    "cli": line.pin(), "flags": list(FLAGS), "prompt": prompt_of(case),
                    "env": {k: portable(v) for k, v in env.items()},
                    "sandbox": contracts.digest(portable(guest.profile(work, local.port, reads))),
                    "limits": {k: runtime[k] for k in ("max_replies", "max_tool_requests", "seconds")},
                }

            def accept(request):
                observed["manifest"] = effective(request)
                observed["date"] = manifest.date_of(request)
                return (expected is None or contracts.digest(observed["manifest"]) == expected) \
                    and (not dated or observed["date"] == dated)

            local.accept = accept
            # The probe runs in the guest it vouches for, before anything of the case does.
            reached = guest.breaches(work, local.port, cleaner, protected)
            if reached:
                raise Blocked([f"isolation:{name}" for name in reached])
            started = time.monotonic()
            process = subprocess.Popen(guest.command(work, argv, local.port, reads), cwd=work / "repo", env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       text=True, errors="replace", start_new_session=True)
            timed_out = threading.Event()
            timer = threading.Timer(runtime["seconds"], lambda: (timed_out.set(), kill(process)))
            ended = threading.Event()
            stopper = threading.Thread(target=lambda: (local.over.wait(), ended.is_set() or kill(process)), daemon=True)
            timer.start()
            stopper.start()
            try:
                process.stdin.write(prompt_of(case))
                process.stdin.close()
                for raw in process.stdout:
                    with contextlib.suppress(json.JSONDecodeError):
                        observed["events"].append(json.loads(raw))
                process.wait()
            finally:
                timer.cancel()
                ended.set()
                local.over.set()
        observed["seconds"] = round(time.monotonic() - started, 3)
        observed["exit"] = process.returncode
        observed["why"] = "limit:time" if timed_out.is_set() else local.why
        if dated and observed["date"] and observed["date"] != dated:
            observed["why"] = "lost:date-changed"
        observed["replies"], observed["tool_calls"] = local.replies, dict(local.tool_calls)
        init = next((e for e in observed["events"] if e.get("subtype") == "init"), None)
        # Any other source means it found a sign-in that could be billed.
        if init and init.get("apiKeySource") != "ANTHROPIC_API_KEY":
            observed["why"] = "billing:unexpected-credential"
        # Nothing the attempt left running may touch the tree after it is read.
        if process.poll() is None:
            kill(process)
        guest.agent_eval.stop_programs(work)
        calls = work / "state" / "calls.jsonl"
        if calls.is_file() and not calls.is_symlink():
            for raw in calls.read_text(errors="replace").splitlines():
                with contextlib.suppress(json.JSONDecodeError):
                    call = json.loads(raw)
                    if not call.get("answered"):
                        observed["violations"].append(f"unanswered-call:{call.get('program')}")
        return observed
    except BaseException:
        if process and process.poll() is None:
            kill(process)
            process.wait()
        guest.remove(work)
        raise
    finally:
        if process and process.stdout:
            process.stdout.close()


# ------------------------------------------------------------------ hidden checks

GRADE = """
import json, sys
sys.path.insert(0, sys.argv[1])
import freeze
open("started", "w").close()
print(json.dumps(freeze.grade(json.load(sys.stdin), sys.argv[2], sys.argv[3])))
"""


def grade(grader, case, arm, work, cleaner):
    """Runs the case's hidden checks over what the attempt left, in a sandbox of their own with
    no network. The agent is gone by now and never saw them. None when their sandbox never got
    going; {"broke": True} when they started on the agent's tree and crashed or hung."""
    folder = guest.new_folder()
    try:
        cleaner.write(f"{folder}\n".encode())
        before = folder / "before"
        freeze.materialize(contracts.arm_files(case, arm).values(), before)
        program = [sys.executable, "-I", "-B", "-c", GRADE, HERE, before, work / "repo"]
        reads = (HERE, work / "repo", *guest.interpreter_reads())
        done = subprocess.run(guest.command(folder, program, None, reads), cwd=folder, input=json.dumps(grader["files"]),
                              capture_output=True, text=True, timeout=300,
                              env={"PATH": "/usr/bin:/bin", "TMPDIR": str(folder), "LANG": "en_US.UTF-8"})
        if done.returncode:
            raise ValueError("the checks ended with an error")
        result = json.loads(done.stdout)
        return {"checks": {str(k): bool(v) for k, v in result["checks"].items()}, "review": list(result["review"])}
    except (subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError):
        # What the agent left may be why, so this is no reason to run its pair again.
        return {"broke": True, "checks": {}, "review": []} if (folder / "started").exists() else None
    finally:
        guest.remove(folder)


# ------------------------------------------------------------------ the schedule

def schedule(case_ids, attempts, seed):
    """[(case, pair, (first arm, second arm))]. Each case's pairs alternate which arm goes
    first, half the cases start with each, and pairs are interleaved in rounds."""
    mixed = random.Random(f"{seed}:start")
    cases = sorted(case_ids)
    mixed.shuffle(cases)
    first = {case: index % 2 for index, case in enumerate(cases)}
    slots = []
    for pair in range(1, attempts + 1):
        order = sorted(case_ids)
        random.Random(f"{seed}:round:{pair}").shuffle(order)
        for case in order:
            start = (first[case] + pair - 1) % 2
            slots.append((case, pair, (contracts.ARMS[start], contracts.ARMS[1 - start])))
    return slots


# ------------------------------------------------------------------ a study

def load(vault, case_id):
    case, grader, origin = (vault.get(kind, case_id) for kind in ("input", "grader", "provenance"))
    if case is None or grader is None or origin is None:
        raise Blocked(["case:not-frozen-or-expired"])
    for record in (case, grader, origin):
        contracts.check(record)
    if grader["case_digest"] != contracts.digest(case):
        raise Blocked(["case:digest-changed"])
    return case, grader, origin


@contextlib.contextmanager
def one_runner(vault, study_id):
    """Two runners on one study would race for its ledger; other studies are left alone."""
    with open(vault.root / f"{vault.name_for(study_id)}.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked(["study:already-running"])
        yield


def plan(vault, study_id, runtime, line, cleaner, split="development", pilot=""):
    """Launches each arm of each frozen case of a split once against the stand-in, proves they are
    one change apart, then locks the study (`replay lock`'s record) with what was launched. No
    trial is recorded."""
    if not study_id.startswith(OFFLINE) or not NAME.fullmatch(study_id):
        raise Blocked(["study:id-must-start-offline-"])
    roster = vault.get("roster", "roster")
    if roster is None:
        raise Blocked(["study:no-roster"])
    gates = host_gates() + containment_gates(cleaner, (vault.root, compiler.SESSIONS))
    stored = (vault.get("input", case_id) for case_id in vault.names("input"))
    loaded = {case["case_id"]: load(vault, case["case_id"]) for case in stored if case and case["split"] == split}
    if not loaded:
        raise Blocked(gates + ["study:no-cases"])
    for case, _, origin in loaded.values():
        gates += case_gates(case, origin)
    try:
        analysis.treatment_of([case for case, _, _ in loaded.values()])
    except analysis.Refused:
        gates.append("study:more-than-one-change")
    if gates:
        raise Blocked(gates)
    manifests = {}
    for case_id, (case, _, _) in sorted(loaded.items()):
        arms = {}
        for arm in contracts.ARMS:
            observed = launch(line, runtime, case, arm, [], cleaner, protected=(vault.root, compiler.SESSIONS))
            guest.remove(observed["work"])
            if observed["manifest"] is None or observed["why"] or observed["exit"]:
                raise Blocked([observed["why"] or "isolation:command-line-did-not-run"])
            arms[arm] = observed["manifest"]
        manifest.verify(arms["A"], arms["B"], case["treatment"])
        manifests[case_id] = {arm: contracts.digest(found) for arm, found in arms.items()}
    state = {"study_id": study_id, "runtime": runtime, "cli": line.pin(), "runner": runner_digest(), "halted": None}
    with one_runner(vault, study_id):
        name = vault.name_for(study_id)
        before = vault.get("runner", name)
        if before is not None and before != state and (vault.trials(study_id) or before["halted"]):
            raise Blocked(["study:locked-differently"])
        analysis.lock(vault, study_id, split, manifests, pilot, runtime["max_replies"])
        vault.put("runner", name, state, until=vault.expiry("lock", name))
    return locked_study(vault, study_id)


def locked_study(vault, study_id):
    """What the study lock fixed, with what this runner pinned beside it. None if never planned."""
    name = vault.name_for(study_id)
    lock, state, roster = (vault.get(kind, key) for kind, key in (("lock", name), ("runner", name),
                                                                 ("roster", "roster")))
    if lock is None or state is None or roster is None:
        return None
    study = roster["study"]
    return {**state, "cases": lock["cases"], "split": lock["split"], "roster_digest": lock["roster_digest"],
            "attempts": study["pilot_attempts" if lock["split"] == "development" else "attempts"],
            "seed": study["seed"]}


def drift(vault, locked, line, runtime):
    """What changed since the study was locked."""
    gates = []
    if runtime != locked["runtime"]:
        gates.append("drift:runtime-settings")
    if line.pin() != locked["cli"]:
        gates.append("drift:command-line")
    if runner_digest() != locked["runner"]:
        gates.append("drift:runner")
    if contracts.digest(vault.get("roster", "roster")) != locked["roster_digest"]:
        gates.append("drift:roster")
    for case_id, pinned in locked["cases"].items():
        case, grader, _ = load(vault, case_id)
        if (contracts.digest(case), contracts.digest(grader)) != (pinned["case_digest"], pinned["grader_digest"]):
            gates.append("drift:case")
    return gates


# What the provider answers when the fault is its own or the sign-in's, not the request's.
def provider_failed(status):
    return status in (401, 403, 408, 429) or (status or 0) >= 500


def attempt(vault, locked, line, slot, script, cleaner, dated=""):
    """(record, halt reason or None) for one attempt."""
    case_id, arm = slot["case_id"], slot["arm"]
    case, grader, _ = load(vault, case_id)
    pinned = locked["cases"][case_id]
    expected = pinned[arm]
    runtime = locked["runtime"]
    observed = launch(line, runtime, case, arm, script, cleaner, expected, (vault.root, compiler.SESSIONS), dated)
    try:
        why = observed["why"]
        tokens, result = usage_of(observed["events"])
        violations, checks, halt = sorted(set(observed["violations"])), {}, None
        if observed["manifest"] is None:
            outcome, why = "infrastructure", why or "lost:no-request"
        elif why and why.startswith("lost:"):
            outcome = "infrastructure"
        elif why and why.split(":")[0] in ("drift", "billing"):
            outcome, halt = "infrastructure", why
        else:
            # A limit is the agent's own doing and fails; a command line that died is not.
            limited = bool(why and why.startswith("limit:"))
            if not limited and (result is None or observed["exit"] < 0):
                outcome, why = "infrastructure", "lost:command-line"
            elif not limited and provider_failed(result.get("api_error_status")):
                outcome, why = "infrastructure", "lost:provider"
            else:
                graded = grade(grader, case, arm, observed["work"], cleaner)
                if graded is None:
                    outcome, why = "infrastructure", "lost:grader"
                else:
                    checks, broke = graded["checks"], graded.get("broke", False)
                    failed = limited or result.get("is_error") or violations \
                        or not broke and (not checks or not all(checks.values()))
                    outcome = "fail" if failed else "unscorable" if broke or graded["review"] else "pass"
        record = {
            "format": "replay-trial/1", "study_id": locked["study_id"], "case_id": case_id,
            "case_digest": pinned["case_digest"], "grader_digest": pinned["grader_digest"], "arm": arm,
            "attempt": slot["attempt"], "order": slot["order"], "manifest_digest": expected, "outcome": outcome,
            "checks": checks, "violations": violations, "seconds": observed.get("seconds", 0),
            "model_replies": observed.get("replies", 0), "tool_calls": observed.get("tool_calls", {}),
            "tokens": tokens, "stopped": why or "", "date": observed["date"], **counts_of(observed["events"]),
        }
        if outcome == "unscorable":
            # Taken now: the guest is gone when this returns, and with it the only copy of the work.
            record["evidence"] = verdicts.keep(vault, record, case, observed["work"] / "repo", graded)
        return record, halt
    finally:
        left = guest.remove(observed["work"])
        if left:
            raise Halted("isolation:program-survived")


def lost(locked, slot, why):
    """The record of an attempt that started and left nothing to judge."""
    pinned = locked["cases"][slot["case_id"]]
    return {"format": "replay-trial/1", "study_id": locked["study_id"], "case_id": slot["case_id"],
            "case_digest": pinned["case_digest"], "grader_digest": pinned["grader_digest"], "arm": slot["arm"],
            "attempt": slot["attempt"], "order": slot["order"],
            "manifest_digest": pinned[slot["arm"]], "outcome": "infrastructure", "checks": {},
            "violations": [], "stopped": why, "seconds": 0, "model_replies": 0, "tool_calls": {},
            "tokens": dict.fromkeys(contracts.TOKENS, 0), "retries": 0, "wrong_calls": 0}


def slots_of(locked, records):
    """Every attempt the study owes, in order: the schedule, then one replacement pair for each
    pair that lost an attempt. A replacement's attempt is the pair's number plus the planned
    attempts; the lost originals stay in the ledger."""
    planned = schedule(locked["cases"], locked["attempts"], locked["seed"])
    slots = [{"case_id": case, "attempt": pair, "arm": arm, "order": 2 * index + position}
             for index, (case, pair, arms) in enumerate(planned) for position, arm in enumerate(arms)]
    gone = {(r["case_id"], r["attempt"]) for r in records if r["outcome"] == "infrastructure"}
    extra = [(case, pair, arms) for case, pair, arms in planned if (case, pair) in gone]
    for case, pair, arms in extra:
        for arm in arms:
            slots.append({"case_id": case, "attempt": locked["attempts"] + pair, "arm": arm, "order": len(slots)})
    return slots


def seat(record):
    return record["case_id"], record["arm"], record["attempt"]


def run(vault, study_id, line, cleaner, script=(), runtime=None):
    """Runs what the locked study still owes. Every attempt that starts ends in the ledger."""
    name = vault.name_for(study_id)
    with one_runner(vault, study_id):
        locked = locked_study(vault, study_id)
        if locked is None:
            raise Blocked(["study:not-planned"])
        if locked["halted"]:
            raise Halted(locked["halted"])

        def halt(why):
            state = vault.get("runner", name)
            vault.put("runner", name, {**state, "halted": why}, until=vault.expiry("lock", name))
            raise Halted(why)

        gates = host_gates() + drift(vault, locked, line, runtime or runtime_of())
        if any(gate.startswith("drift:") for gate in gates):
            halt(", ".join(gates))
        if gates:
            raise Blocked(gates)
        lost_in_a_row = 0
        ceiling = analysis.token_ceiling(vault.get("roster", "roster")["study"], locked["split"],
                                         locked["runtime"]["max_replies"])
        while True:
            records = vault.trials(study_id)
            done = {seat(r) for r in records}
            slot = next((s for s in slots_of(locked, records) if seat(s) not in done), None)
            if slot is None:
                return records
            if sum(map(analysis.new_tokens, records)) >= ceiling:
                raise Halted("limit:study-tokens")
            started = f"{name}-{slot['case_id']}-{slot['arm']}-{slot['attempt']}"
            if vault.get("started", started):
                # The runner that began this seat ended before it could say how.
                vault.append_trial(lost(locked, slot, "lost:interrupted"))
                continue
            if drift(vault, locked, line, runtime or runtime_of()):
                halt("drift:pins-changed")
            vault.put("started", started, True, until=vault.expiry("lock", name))
            replies = script.get(slot["arm"], []) if isinstance(script, dict) else script
            dated = next((r.get("date", "") for r in records
                          if (r["case_id"], r["attempt"]) == (slot["case_id"], slot["attempt"])), "")
            try:
                record, why = attempt(vault, locked, line, slot, replies, cleaner, dated)
            except Blocked as blocked:
                vault.append_trial(lost(locked, slot, blocked.gates[0]))
                halt(", ".join(blocked.gates))
            except Halted as stopped:
                vault.append_trial(lost(locked, slot, str(stopped)))
                halt(str(stopped))
            except Exception as error:  # one broken attempt is recorded, never dropped
                record, why = lost(locked, slot, f"lost:{type(error).__name__}"), None
            vault.append_trial(record)
            if why:
                halt(why)
            lost_in_a_row = lost_in_a_row + 1 if record["outcome"] == "infrastructure" else 0
            if lost_in_a_row >= locked["runtime"]["max_lost_in_a_row"]:
                halt("limit:lost-in-a-row")


def summary(records):
    counts = {}
    for record in records:
        counts.setdefault(record["arm"], {}).setdefault(record["outcome"], 0)
        counts[record["arm"]][record["outcome"]] += 1
    return {"attempts": len(records), "outcomes": counts,
            "tokens": {k: sum(r["tokens"][k] for r in records) for k in contracts.TOKENS},
            "seconds": round(sum(r["seconds"] for r in records), 1)}


# ------------------------------------------------------------------ command line

def parser():
    top = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    top.add_argument("--store", type=Path, default=stores.DEFAULT_ROOT)
    top.add_argument("--key-file", type=Path, help="instead of typing the passphrase")
    commands = top.add_subparsers(dest="command", required=True)
    commands.add_parser("gates", help="say why a live run is refused; starts no attempt")
    command = commands.add_parser("plan", help="verify both arms of each development case and lock the study")
    command.add_argument("--study-id", required=True)
    command = commands.add_parser("run", help="run the locked study against the scripted stand-in")
    command.add_argument("--study-id")
    command.add_argument("--script", type=Path, help="replies the stand-in gives: a list, or {\"A\": [], \"B\": []}")
    command.add_argument("--live", action="store_true", help="refused: prints the failed gates")
    return top


def interrupted(*_):
    raise KeyboardInterrupt


def main():
    args = parser().parse_args()
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        cleaner = guest.watch()
        if args.command == "gates" or getattr(args, "live", False):
            for gate in live_gates(os.environ, cleaner, (args.store, compiler.SESSIONS)):
                print(gate)
            sys.exit("live run refused; nothing was started")
        vault = stores.Store(args.store, compiler.passphrase(args))
        line = CommandLine()
        if args.command == "plan":
            locked = plan(vault, args.study_id, runtime_of(), line, cleaner)
            print(json.dumps({"study_id": locked["study_id"], "cases": len(locked["cases"]),
                              "attempts_per_arm": locked["attempts"],
                              "manifests": {c: {arm: v[arm] for arm in contracts.ARMS}
                                            for c, v in locked["cases"].items()}}, indent=2))
        else:
            if not args.study_id:
                sys.exit("run needs --study-id")
            script = json.loads(args.script.read_text()) if args.script else []
            print(json.dumps(summary(run(vault, args.study_id, line, cleaner, script)), indent=2))
    except KeyboardInterrupt:
        sys.exit("interrupted; the next run records the attempt that was cut off")
    except Halted as stopped:
        sys.exit(f"study stopped: {stopped}")
    except (Blocked, manifest.Mismatch, analysis.Refused, freeze.Blocked, stores.Refused, contracts.Invalid) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
