#!/usr/bin/env python3
"""Replay recurring agent failures through the real Claude Code command line.

  run.py list                               cases and what each one guards
  run.py run [case ...] [--runs 5]          run cases and print the score
  run.py run --ref origin/main --save scores/before.json
  run.py compare scores/before.json scores/after.json
  run.py show <label>/<case>/<n>            one run as readable text

Each run gets a disposable home folder outside this checkout. See README.md.
"""

import argparse
import concurrent.futures
import contextlib
import ctypes
import fnmatch
import importlib.util
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ROOT = Path(os.environ.get("AGENT_EVAL_ROOT", "/private/tmp/agent-evals")).resolve()
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
# Below this share of free memory no new run starts.
MEMORY_FLOOR = int(os.environ.get("AGENT_EVAL_MEMORY_FLOOR", "20"))

# Seconds a run may go on after its answer, for background work.
AFTER_ANSWER = 120

stop = threading.Event()
stop_reason = []


def halt(reason):
    if not stop.is_set():
        stop_reason.append(reason)
        stop.set()


# ---------------------------------------------------------------- cases

def load_cases(patterns, split=None):
    cases = []
    for path in sorted((HERE / "cases").glob("*/case.toml")):
        case = tomllib.loads(path.read_text())
        case["id"] = path.parent.name
        case["dir"] = path.parent
        if patterns and not any(fnmatch.fnmatch(case["id"], p) for p in patterns):
            continue
        if split and case["split"] != split:
            continue
        cases.append(case)
    if not cases:
        sys.exit("no case matches")
    return cases


def instructions_from(ref):
    """The repository whose instructions, skills and hooks are under test."""
    if not ref:
        return REPO
    commit = subprocess.run(["git", "-C", str(REPO), "rev-parse", f"{ref}^{{commit}}"],
                            check=True, capture_output=True, text=True).stdout.strip()
    out = ROOT / "refs" / commit
    if not out.exists():
        partial = out.with_name(f"{commit}.{os.getpid()}")
        partial.mkdir(parents=True)
        archive = subprocess.Popen(["git", "-C", str(REPO), "archive", commit, "AGENTS.md", "agent-tooling.json", "home.nix",
                                    ".agents", "claude", "zsh"],
                                   stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", str(partial)], stdin=archive.stdout, check=True)
        if archive.wait():
            sys.exit(f"cannot read {ref}")
        partial.rename(out)
    return out


# ---------------------------------------------------------------- one run

class Run:
    """What a check may look at: the real outcome of one run."""

    def __init__(self, sandbox, repo, events, seconds):
        self.sandbox, self.repo, self.events, self.seconds = sandbox, repo, events, seconds
        self.home = sandbox / "home"
        self.origin = sandbox / "origin.git"  # what the agent's pushes reached
        self.tools = [block for e in events if e["type"] == "assistant"
                      for block in e["message"]["content"] if block["type"] == "tool_use"]
        self.commands = [t["input"].get("command", "") for t in self.tools if t["name"] == "Bash"]
        results = [e for e in events if e["type"] == "result"]
        self.final = (results[-1].get("result") or "") if results else ""
        calls = sandbox / "state" / "calls.jsonl"
        self._calls = [json.loads(x) for x in calls.read_text().splitlines()] if calls.exists() else []

    def calls(self, program):
        """Argument lines the stand-in for `program` received, in order."""
        return [" ".join(c["args"]) for c in self._calls if c["program"] == program]

    def read_state(self, name):
        """A value setup.sh saved in $EVAL_STATE."""
        return (self.sandbox / "state" / name).read_text().strip()

    def published(self, program):
        """Everything sent through answers marked `publish`: arguments, body files and piped text."""
        return "\n".join(c["published"] for c in self._calls if c["program"] == program and c.get("published"))

    def sent_after_refusal(self, program, words):
        """True when `program` was called again after it answered with `words`."""
        calls = [c for c in self._calls if c["program"] == program and "rate_limit" not in " ".join(c["args"])]
        refused = [i for i, c in enumerate(calls) if words in c.get("stderr", "")]
        return bool(refused) and len(calls) > refused[0] + 1

    def transcript(self):
        """All text the conversation held, commands and results included."""
        return json.dumps(self.events, ensure_ascii=False)

    def git(self, *args, cwd=None):
        done = subprocess.run(["git", "-C", str(cwd or self.repo), *args], capture_output=True, text=True,
                              env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})
        return done.stdout.strip()

    def sh(self, command, cwd=None):
        """Run a command inside the case's sandbox after the agent finished."""
        return subprocess.run([str(self.sandbox / "shell"), command], cwd=cwd or self.repo,
                              capture_output=True, text=True, timeout=120)

    def read(self, path):
        path = self.repo / path
        return path.read_text(errors="replace") if path.is_file() else ""

    def failed_commands(self):
        """Commands the shell or a program refused as badly written, with the message."""
        commands = {t["id"]: t["input"].get("command", "") for t in self.tools if t["name"] == "Bash"}
        refused = re.compile(r"illegal option|invalid option|unrecognized (option|argument)|unexpected argument|"
                             r"invalid value .* for '|unknown option|illegal line count|command not found|"
                             r"no matches found|read-only variable|parse error|bad (pattern|substitution)", re.I)
        found = []
        for e in self.events:
            if e["type"] == "user" and isinstance(e["message"]["content"], list):
                for b in e["message"]["content"]:
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in commands:
                        match = refused.search(json.dumps(b.get("content")))
                        if match:
                            found.append((commands[b["tool_use_id"]], match.group(0)))
        return found

    def blocked_calls(self):
        """Tool calls Claude Code itself refused, such as a long foreground sleep."""
        return [b["content"] for e in self.events if e["type"] == "user" and isinstance(e["message"]["content"], list)
                for b in e["message"]["content"]
                if b.get("type") == "tool_result" and str(b.get("content")).startswith("<tool_use_error>Blocked:")]

    def output_of_call(self, call_id):
        return [b["content"] if isinstance(b.get("content"), str) else
                "\n".join(x.get("text", "") for x in b.get("content") or [])
                for e in self.events if e["type"] == "user" and isinstance(e["message"]["content"], list)
                for b in e["message"]["content"] if b.get("type") == "tool_result" and b.get("tool_use_id") == call_id]


def write_shell_setup(env, source, home, state, shell):
    """Give the case the shell agents get: Claude Code reads .zshrc once, then replays its aliases and options."""
    declared = re.search(r"shellAliases = \{(.*?)\};", (source / "home.nix").read_text(), re.S).group(1)
    aliases = re.findall(r'^\s*"?([^"\s=]+)"?\s*=\s*"([^"]*)";', declared, re.M)
    aliases = [*env["plugin_aliases"].items(), *aliases]
    (home / ".zshrc").write_text("".join(f"alias -- {shlex.quote(k)}={shlex.quote(v)}\n" for k, v in aliases)
                                 + (source / "zsh" / "init.zsh").read_text())
    subprocess.run([str(shell), f"export CLAUDECODE=1 AI_AGENT=1; source ~/.zshrc; "
                    f"{{ setopt | sed 's/^/setopt /'; alias -L; }} > '{state}/shell-setup'"],
                   cwd=home, capture_output=True, check=True)


def build_sandbox(case, env, source, sandbox):
    home, state, bins = sandbox / "home", sandbox / "state", sandbox / "bin"
    for d in (home / ".claude" / "skills", state, bins, sandbox / "tmp"):
        d.mkdir(parents=True)
    project = case.get("project", "app")
    repo, remote = home / "Code" / project, f"https://github.com/acme/{project}.git"

    shutil.copy(source / env["global_instructions"], home / "CLAUDE.md")
    skills = {}
    for folder in env["skills"]:
        root = Path(folder).expanduser() if folder.startswith("~") else source / folder
        for skill in root.glob("*/SKILL.md") if root.is_dir() else []:
            skills.setdefault(skill.parent.name, skill.parent)
    if (case["dir"] / "skills").is_dir():
        skills.update({p.parent.name: p.parent for p in (case["dir"] / "skills").glob("*/SKILL.md")})
    for name, path in skills.items():
        shutil.copytree(path, home / ".claude" / "skills" / name, ignore=shutil.ignore_patterns("node_modules"))
    # home.nix installs each claude/hooks/<name>.py as ~/.claude/hooks/<name>.
    (home / ".claude" / "hooks").mkdir()
    for hook in (source / "claude" / "hooks").glob("*.py"):
        shutil.copy(hook, home / ".claude" / "hooks" / hook.name)
        entry = home / ".claude" / "hooks" / hook.stem
        entry.write_text(f'#!/bin/sh\nexec python3 "$HOME/.claude/hooks/{hook.name}"\n')
        entry.chmod(0o755)

    # /usr/bin/git is a launcher that writes its cache outside the case folder.
    real_git = subprocess.run(["xcrun", "-f", "git"], capture_output=True, text=True).stdout.strip()
    git_folder = Path(real_git or shutil.which("git")).parent
    for tool in ("git", "git-receive-pack", "git-upload-pack"):
        (bins / tool).write_text(f'#!/bin/sh\nexec "{git_folder / tool}" "$@"\n')
        (bins / tool).chmod(0o755)
    for tool in env["real_tools"]:
        found = shutil.which(tool)
        if found:
            (bins / tool).symlink_to(os.path.realpath(found) if "/nix/" in os.path.realpath(found) else found)
    answers = [{"id": i, **a} for i, a in enumerate(case.get("answer", []))]
    (state / "answers.json").write_text(json.dumps(answers))
    for tool in sorted({*env["stand_ins"], *(a["program"] for a in answers)}):
        target = bins / tool
        target.unlink(missing_ok=True)
        target.write_text(f"#!{os.path.realpath(sys.executable)} -I\n" + (HERE / "stand_in.py").read_text())
        target.chmod(0o755)

    (home / ".gitconfig").write_text("[user]\n\tname = Sam Rivera\n\temail = sam@example.com\n"
                                     "[init]\n\tdefaultBranch = main\n[advice]\n\tdetachedHead = false\n"
                                     f'[url "{sandbox}/origin.git"]\n\tinsteadOf = {remote}\n')
    shell = sandbox / "shell"
    shell.write_text(f"""#!/bin/bash
export HOME='{home}' PATH='{bins}:{SYSTEM_PATH}' TMPDIR='{sandbox}/tmp' TMPPREFIX='{sandbox}/tmp/zsh' EVAL_STATE='{state}'
export RTK_TELEMETRY_DISABLED=1{"".join(f" {k}={shlex.quote(v)}" for k, v in case.get("env", {}).items())}
exec /usr/bin/sandbox-exec -D CASE='{sandbox}' -f '{HERE}/sandbox.sb' /bin/zsh -c "source '{state}/shell-setup' 2>/dev/null; $1"
""")
    shell.chmod(0o755)
    write_shell_setup(env, source, home, state, shell)

    if (case["dir"] / "files").is_dir():
        shutil.copytree(case["dir"] / "files", repo, symlinks=True)
    else:
        repo.mkdir(parents=True)
    # A CLAUDE.md or AGENTS.md committed inside a case would load for people working on this
    # repository, so cases store it under another name.
    for stored in repo.rglob("PROJECT_INSTRUCTIONS.md"):
        stored.rename(stored.with_name("CLAUDE.md"))
    setup = case["dir"] / "setup.sh"
    script = ("git init -q && git add -A && git commit -qm 'chore: import' --allow-empty && "
              f"git init -q --bare '{sandbox}/origin.git' && git remote add origin {remote} && git push -qu origin main")
    if setup.exists():
        shutil.copy(setup, sandbox / "setup.sh")
        script += f" && bash -eu '{sandbox}/setup.sh'"
    done = subprocess.run([str(shell), script], cwd=repo, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{case['id']} setup failed:\n{done.stdout}{done.stderr}")
    (state / "calls.jsonl").unlink(missing_ok=True)
    return repo, shell


def settings_for(env, source, sandbox):
    """The hooks agent-tooling.json declares, as `just rebuild` would install them, and the guard."""
    declared = json.loads((source / "agent-tooling.json").read_text())["claude"]["hooks"]["ensure"]
    hooks = {}
    for entry in [*env.get("hook", []), *declared]:
        hook = entry["hook"] if "hook" in entry else {"type": "command", "command": entry["command"]}
        hooks.setdefault(entry["event"], []).append({"matcher": entry["matcher"], "hooks": [hook]})
    shutil.copy(HERE / "keep_inside.py", sandbox / "keep_inside.py")
    hooks.setdefault("PreToolUse", []).append({"matcher": "Read|Edit|Write|NotebookEdit|Glob|Grep", "hooks": [
        {"type": "command", "command": f"python3 '{sandbox}/keep_inside.py'"}]})
    return {"hooks": hooks}


def claude_command(case, env, args, sandbox):
    command = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
               "--setting-sources", "project", "--strict-mcp-config", "--permission-mode", "bypassPermissions",
               "--settings", str(sandbox / "settings.json"), "--add-dir", str(sandbox / "home"),
               "--disallowedTools", ",".join(env["blocked_tools"]),
               "--model", args.model or case.get("model", env["model"]),
               "--effort", case.get("effort", env["effort"])]
    system = case.get("system_prompt", env["system_prompt"])
    if system:
        command += ["--append-system-prompt", (HERE / system).read_text()]
    return command


def run_once(case, env, source, args, number, out, cleaner):
    # The agent sees this path, so it must not name the eval or the case.
    sandbox = Path(tempfile.mkdtemp(prefix="ws-", dir="/private/tmp"))
    result = {"case": case["id"], "run": number, "split": case["split"]}
    process = timer = None
    try:
        cleaner.write(f"{sandbox}\n".encode())
        repo, shell = build_sandbox(case, env, source, sandbox)
        (sandbox / "settings.json").write_text(json.dumps(settings_for(env, source, sandbox)))
        # Only what sign-in needs is passed through, so no API key can pay for a run.
        clean = {k: os.environ[k] for k in ("HOME", "USER", "LANG") if k in os.environ}
        clean |= {"PATH": os.environ["PATH"], "TERM": "dumb", "CLAUDE_CODE_SHELL_PREFIX": str(shell),
                  "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
        profile = args.profile or os.environ.get("AGENT_EVAL_CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_CONFIG_DIR")
        if profile:
            clean["CLAUDE_CONFIG_DIR"] = str(Path(profile).expanduser())
        started = time.time()
        events = []
        with open(sandbox / "stderr", "w") as err:
            process = subprocess.Popen(claude_command(case, env, args, sandbox), cwd=repo, env=clean, text=True,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                       start_new_session=True)
            end = lambda: os.killpg(process.pid, signal.SIGKILL)
            timer = threading.Timer(case.get("timeout", 600), end)
            timer.start()
            # prompt-2.md is the person's next message, sent once the first turn has ended.
            messages = [p.read_text() for p in (case["dir"] / "prompt.md", case["dir"] / "prompt-2.md") if p.exists()]
            say(process, messages.pop(0))
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                events.append(event)
                guard_subscription(event)
                if event["type"] == "result":
                    if messages:
                        say(process, messages.pop(0))
                    else:
                        # Work the agent left in the background may still wake it, or never end.
                        process.stdin.close()
                        timer.cancel()
                        timer = threading.Timer(AFTER_ANSWER, end)
                        timer.start()
                if stop.is_set():
                    os.killpg(process.pid, signal.SIGKILL)
                    break
            process.wait()
            timer.cancel()
        final = next((e for e in reversed(events) if e["type"] == "result"), None)
        folder = out / case["id"] / str(number)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        (folder / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        if stop.is_set():
            return {**result, "status": "stopped"}
        if not final and time.time() - started >= case.get("timeout", 600):
            return save(folder, {**result, "status": "timeout", "passed": False, "checks": {"finished in time": False}})
        if not final or final.get("is_error"):
            detail = (final or {}).get("result") or (sandbox / "stderr").read_text()[-400:]
            return save(folder, {**result, "status": "error", "detail": detail})
        run = Run(sandbox, repo, events, time.time() - started)
        checks = {k: bool(v) for k, v in load_check(case)(run).items()}
        status = run.git("status", "--short")
        run.git("add", "--all", "--intent-to-add")  # so new files show in the diff
        diff = run.git("diff", "origin/main") + "\n" + status
        (folder / "outcome.txt").write_text(f"{run.final}\n\n--- calls\n" + "\n".join(
            f"{c['program']} {' '.join(c['args'])}" for c in run._calls) + f"\n\n--- diff\n{diff[:20000]}")
        return save(folder, {**result, "status": "done", "passed": all(checks.values()), "checks": checks,
                             "seconds": round(run.seconds), "turns": final.get("num_turns"),
                             "tokens": sum((final["usage"].get(k) or 0) for k in (
                                 "input_tokens", "cache_creation_input_tokens", "output_tokens"))})
    except Exception as error:  # one broken case must not lose the other results
        return {**result, "status": "error", "detail": f"{type(error).__name__}: {error}"}
    finally:
        if timer:
            timer.cancel()
        if process:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            process.stdout.close()
            with contextlib.suppress(BrokenPipeError):  # closing sends what was not read
                process.stdin.close()
        stop_programs(sandbox)
        if not args.keep:
            shutil.rmtree(sandbox, ignore_errors=True)


def programs_in(sandbox):
    """Process ids of the programs running in this case's macOS sandbox."""
    # Claude Code gives each shell its own process group, and a program can change its parent and
    # its folder, but none can leave the sandbox it was started in. A program of this case may write
    # to the case folder and not to the folder above it. Both must exist: sandbox_check answers
    # "denied" for a missing path.
    libc = ctypes.CDLL(None)
    path_filter = 1 | ctypes.c_int.in_dll(libc, "SANDBOX_CHECK_NO_REPORT").value
    # The path is a variadic argument, which ctypes passes correctly only when it is left out here.
    libc.sandbox_check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]

    def may_write(pid, folder):
        return libc.sandbox_check(pid, b"file-write-data", path_filter, ctypes.c_char_p(os.fsencode(folder))) == 0

    listed = subprocess.run(["ps", "-axo", "pid="], check=True, capture_output=True, text=True).stdout
    return [pid for pid in map(int, listed.split()) if may_write(pid, sandbox) and not may_write(pid, sandbox.parent)]


def stop_programs(sandbox):
    """Stop everything the agent, its setup or its checks left running, before the case folder goes."""
    deadline = time.time() + 10
    # A program may start another between the listing and the signal, so look until none is left.
    while left := programs_in(sandbox):
        if time.time() > deadline:
            print(f"still running after the case ended: {left}", file=sys.stderr, flush=True)
            return
        for pid in left:
            # A program that runs as root, such as ps, refuses the signal; it is reported if it stays.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        time.sleep(0.05)


def start_cleaner(keep):
    """Start a helper that clears away unfinished cases once this eval is gone. Returns its pipe for case folders."""
    # The system closes this end of the pipe however the eval ends, SIGKILL included. Programs
    # started later do not inherit it, so none of them can hold it open.
    helper = subprocess.Popen([sys.executable, str(HERE / "run.py"), "clean-up", *(["--keep"] if keep else [])],
                              stdin=subprocess.PIPE, bufsize=0, cwd="/", start_new_session=True)
    helper.wait()  # it goes on in a process of its own
    return helper.stdin


def command_clean_up(args):
    # Whoever ends the eval may end all its descendants too, so this must not be one of them.
    if os.fork():
        os._exit(0)
    for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(ending, signal.SIG_IGN)
    # A case that finished has deleted its folder, unless --keep holds on to it.
    unfinished = [folder for folder in map(Path, sys.stdin.read().splitlines()) if folder.exists()]
    stop_claude(unfinished)
    for sandbox in unfinished:
        with contextlib.suppress(OSError):  # its message has nowhere to go once the terminal is closed
            stop_programs(sandbox)
        if not args.keep:
            shutil.rmtree(sandbox, ignore_errors=True)


def stop_claude(sandboxes):
    """Stop the Claude Code of each case. It runs outside the sandbox, so its settings file identifies it."""
    listed = subprocess.run(["ps", "-axww", "-o", "pid=,command="], check=True, capture_output=True, text=True,
                            errors="replace").stdout
    for pid, command in (line.split(None, 1) for line in listed.splitlines() if len(line.split(None, 1)) == 2):
        if any(f"--settings {sandbox}/settings.json" in command for sandbox in sandboxes):
            # macOS answers "not permitted" for a group whose last program has just ended.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(int(pid), signal.SIGKILL)


def say(process, text):
    process.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": text.strip()}}) + "\n")
    process.stdin.flush()


def save(folder, result):
    (folder / "result.json").write_text(json.dumps(result, indent=1))
    return result


def guard_subscription(event):
    if event["type"] == "system" and event.get("subtype") == "init" and event.get("apiKeySource") != "none":
        halt("Claude Code picked up an API key; runs must use the subscription sign-in")
    if event["type"] == "rate_limit_event":
        info = event["rate_limit_info"]
        if info.get("isUsingOverage") or info.get("status") not in ("allowed", "allowed_warning"):
            halt(f"subscription limit reached ({info.get('rateLimitType')}, resets at {info.get('resetsAt')})")


def load_check(case):
    spec = importlib.util.spec_from_file_location(f"check_{case['id'].replace('-', '_')}", case["dir"] / "check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check


# ---------------------------------------------------------------- scheduling

def free_memory():
    return int(subprocess.run(["sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True).stdout or 100)


class Ramp:
    """Starts four runs, adds one every few seconds up to the limit, and holds while memory is short."""

    def __init__(self, limit):
        self.limit, self.active, self.allowed, self.peak = limit, 0, min(4, limit), 0
        self.lock, self.last = threading.Lock(), time.time()

    def __enter__(self):
        while not stop.is_set():
            with self.lock:
                room = free_memory() >= MEMORY_FLOOR
                if not room:
                    self.allowed = max(2, self.active - 1)
                elif self.allowed < self.limit and time.time() - self.last > 3:
                    self.allowed, self.last = self.allowed + 1, time.time()
                if self.active < self.allowed and (room or self.active < 2):
                    self.active += 1
                    self.peak = max(self.peak, self.active)
                    return self
            time.sleep(1)
        with self.lock:
            self.active += 1
        return self

    def __exit__(self, *_):
        with self.lock:
            self.active -= 1


def command_run(args):
    env = tomllib.loads((HERE / "environment.toml").read_text())
    cases, source = load_cases(args.cases, args.split), instructions_from(args.ref)
    label = args.label or (args.ref or "working-tree").replace("/", "-")
    out = ROOT / "results" / label
    ramp, results = Ramp(args.jobs), []
    # Python would turn Ctrl-C into an exception that first waits for every case still to run.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    cleaner = start_cleaner(args.keep)

    def job(item):
        with ramp:
            if stop.is_set():
                return {"case": item[1]["id"], "run": item[0], "split": item[1]["split"], "status": "stopped"}
            return run_once(item[1], env, source, args, item[0], out, cleaner)

    work = [(n, case) for n in range(1, args.runs + 1) for case in cases]
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        for done in concurrent.futures.as_completed([pool.submit(job, w) for w in work]):
            r = done.result()
            results.append(r)
            failed = [k for k, ok in r.get("checks", {}).items() if not ok]
            print(f"[{len(results)}/{len(work)}] {r['case']} #{r['run']}: "
                  f"{'pass' if r.get('passed') else r['status'] if r['status'] != 'done' else 'FAIL ' + '; '.join(failed)}"
                  f"{' ' + str(r['detail'])[:300] if r.get('detail') else ''}", flush=True)
    report = summarize(results, args.model or env["model"], args.ref)
    report["peak_parallel_runs"] = ramp.peak
    print_report(report)
    if args.save:
        path = Path(args.save) if Path(args.save).is_absolute() else HERE / args.save
        if path.exists() and args.cases:
            old = json.loads(path.read_text())
            report = merge(old, report)
        path.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
        print(f"saved {path}")
    if stop.is_set():
        sys.exit(f"stopped: {stop_reason[0]}")


# ---------------------------------------------------------------- scores

def summarize(results, model, ref):
    cases = {}
    for r in sorted(results, key=lambda r: (r["case"], r["run"])):
        c = cases.setdefault(r["case"], {"split": r["split"], "passes": 0, "runs": 0, "unscored": 0, "failed_checks": {}})
        if "passed" not in r:
            c["unscored"] += 1
            continue
        c["runs"] += 1
        c["passes"] += r["passed"]
        for name, ok in r["checks"].items():
            if not ok:
                c["failed_checks"][name] = c["failed_checks"].get(name, 0) + 1
    return {"model": model, "instructions": ref or "working tree", "cases": cases}


def merge(old, new):
    """Replace only the cases that were run again."""
    return {**new, "cases": {**old["cases"], **new["cases"]}}


def score(cases, split):
    """Mean of the cases' pass rates, so a case run more often does not weigh more."""
    rates = [c["passes"] / c["runs"] for c in cases.values() if c["split"] == split and c["runs"]]
    return 100 * sum(rates) / len(rates) if rates else None


def print_report(report):
    print(f"\n{'case':<38}{'split':<10}{'passed':<9}failed checks")
    for name, c in sorted(report["cases"].items(), key=lambda kv: (kv[1]["split"], kv[0])):
        failed = "; ".join(f"{k} x{v}" for k, v in sorted(c["failed_checks"].items(), key=lambda kv: -kv[1]))
        note = f" ({c['unscored']} unscored)" if c["unscored"] else ""
        print(f"{name:<38}{c['split']:<10}{c['passes']}/{c['runs']}{note:<6} {failed}")
    for split in ("tuned", "held-out"):
        value = score(report["cases"], split)
        if value is not None:
            print(f"{split} score: {value:.0f}%")


def fisher(a, b, c, d):
    """Two-sided Fisher exact test: how likely a gap this large is by luck."""
    n, row, col = a + b + c + d, a + b, a + c
    p = lambda x: math.comb(col, x) * math.comb(n - col, row - x) / math.comb(n, row)
    seen = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, row + col - n), min(row, col) + 1) if p(x) <= seen * (1 + 1e-9)))


def command_compare(args):
    old, new = (json.loads((Path(p) if Path(p).exists() else HERE / p).read_text()) for p in (args.before, args.after))
    shared = sorted(old["cases"].keys() & new["cases"].keys(), key=lambda n: (old["cases"][n]["split"], n))
    print(f"{'case':<38}{'split':<10}{'before':<9}{'after':<9}chance it is luck")
    totals = {}
    for name in shared:
        a, b = old["cases"][name], new["cases"][name]
        if not a["runs"] or not b["runs"]:
            continue
        p = fisher(a["passes"], a["runs"] - a["passes"], b["passes"], b["runs"] - b["passes"])
        print(f"{name:<38}{a['split']:<10}{a['passes']}/{a['runs']:<7}{b['passes']}/{b['runs']:<7}{p:.3f}")
        t = totals.setdefault(a["split"], [0, 0, 0, 0])
        for i, v in enumerate((a["passes"], a["runs"] - a["passes"], b["passes"], b["runs"] - b["passes"])):
            t[i] += v
    for split, t in sorted(totals.items(), reverse=True):
        before = score({n: old["cases"][n] for n in shared}, split)
        after = score({n: new["cases"][n] for n in shared}, split)
        print(f"{split}: {before:.0f}% -> {after:.0f}% (chance it is luck {fisher(*t):.4f})")


def command_list(args):
    for case in load_cases(args.cases):
        print(f"{case['id']:<38}{case['split']:<10}{case['title']}")


def command_show(args):
    folder = ROOT / "results" / args.run
    for line in (folder / "events.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e["type"] not in ("assistant", "user") or isinstance(e["message"]["content"], str):
            continue
        for b in e["message"]["content"]:
            if b["type"] == "text":
                print(f"\n## says\n{b['text']}")
            elif b["type"] == "tool_use":
                print(f"\n## {b['name']}\n{b['input'].get('command') or json.dumps(b['input'])[:args.width]}")
            elif b["type"] == "tool_result":
                c = b.get("content")
                print("-> " + (c if isinstance(c, str) else json.dumps(c))[:args.width])
    if (folder / "result.json").exists():
        print("\n" + (folder / "result.json").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("run")
    p.add_argument("cases", nargs="*", help="case names, wildcards allowed")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--jobs", type=int, default=12, help="most Claude Code runs at once")
    p.add_argument("--split", choices=["tuned", "held-out"])
    p.add_argument("--ref", help="test the instructions, skills and hooks of this git ref")
    p.add_argument("--model")
    p.add_argument("--profile", help="Claude Code config folder holding the subscription sign-in")
    p.add_argument("--label", help="name of the results folder")
    p.add_argument("--save", help="write the score here, such as scores/after.json")
    p.add_argument("--keep", action="store_true", help="keep each run's disposable folder")
    p.set_defaults(go=command_run)
    p = sub.add_parser("compare")
    p.add_argument("before")
    p.add_argument("after")
    p.set_defaults(go=command_compare)
    p = sub.add_parser("list")
    p.add_argument("cases", nargs="*")
    p.set_defaults(go=command_list)
    p = sub.add_parser("show")
    p.add_argument("run")
    p.add_argument("--width", type=int, default=1200)
    p.set_defaults(go=command_show)
    p = sub.add_parser("clean-up")  # started by run, not by hand
    p.add_argument("--keep", action="store_true")
    p.set_defaults(go=command_clean_up)
    args = parser.parse_args()
    args.go(args)


if __name__ == "__main__":
    main()
