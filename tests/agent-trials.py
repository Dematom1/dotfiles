#!/usr/bin/env python3
"""Run with ./tests/agent-trials.py; needs macOS, Claude Code on the PATH and full git history.
It signs in nowhere and calls no model: the command line talks to a scripted stand-in on this
computer from inside a sandbox with no other way out.

Intent, from the ask and its approved plan: trials of one skill, instruction, tool or MCP
server differ in that one thing; attempts cannot send, spend or read the person's files; an
unsafe or changed setup starts nothing; an interrupted run leaves no program behind and loses
no record; concurrent work survives.

The cases are the public updater example with an invented session log, and invented skills,
programs and servers.
"""

import contextlib
import copy
import ctypes
import itertools
import io
import json
import os
from pathlib import Path
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
REPLAY = REPO / "evals/replay"
EXAMPLE = REPLAY / "examples/updater-migration"
sys.path.insert(0, str(REPLAY))
import analysis  # noqa: E402
import contracts  # noqa: E402
import freeze  # noqa: E402
import guest  # noqa: E402
import manifest  # noqa: E402
import model  # noqa: E402
import store as stores  # noqa: E402
import trials  # noqa: E402
import verdicts  # noqa: E402

BEFORE = tomllib.loads((EXAMPLE / "case.toml").read_text())["source"]["revision"]
STUDY = tomllib.loads((REPLAY / "study.toml").read_text())
PASSPHRASE = "a long passphrase for tests only"
NO_CLI = "needs macOS and Claude Code on the PATH"
RUNNABLE = sys.platform == "darwin" and shutil.which("claude")

SERVER = '''import json, sys
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message["method"]
    if method == "initialize":
        result = {"protocolVersion": message["params"]["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "notes", "version": "1"}, "instructions": "Use lookup for release notes."}
    elif method == "tools/list":
        result = {"tools": [{"name": "lookup", "description": "Look up a release note.",
                             "inputSchema": {"type": "object", "properties": {}}}]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": "the orchard note"}]}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
'''
SKILL = "---\nname: release-check\ndescription: Check every file a release touches.\n---\nSay HARBOR when loaded.\n"
PROGRAM = "#!/bin/sh\necho ledger-lint found nothing\n"


def footprint(pid):
    """A process's memory as Activity Monitor counts it, compressed and swapped included."""
    usage = (ctypes.c_uint64 * 32)()
    if ctypes.CDLL(None).proc_pid_rusage(pid, 0, usage):
        return 0
    return usage[9]  # ri_phys_footprint, after the 16 bytes of the uuid


def tree(root):
    pairs = [line.split() for line in
             subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines()]
    found = [root]
    for pid in found:
        found += [int(child) for child, parent in pairs if int(parent) == pid]
    return found


def limited(argv, memory, seconds, **options):
    """(why it was stopped or None, exit code). Watched from outside: a loop inside the
    interpreter can hold it so that no thread of its own gets to run."""
    process = subprocess.Popen(argv, **options)
    deadline, why = time.monotonic() + seconds, None
    try:
        while process.poll() is None and why is None:
            if time.monotonic() > deadline:
                why = "time"
            elif sum(map(footprint, tree(process.pid))) > memory:
                why = "memory"
            else:
                time.sleep(0.2)
    finally:
        if process.poll() is None:
            for pid in reversed(tree(process.pid)):
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
        process.wait()
    return why, process.returncode


def bash(command, **extra):
    return {"tool": "Bash", "input": {"command": command}, **extra}


def freeze_case(root, treatment=None, files=()):
    """The public example, optionally with another treatment, frozen into a store of its own."""
    definition = root / "definition"
    shutil.copytree(EXAMPLE, definition)
    if treatment:
        text = (definition / "case.toml").read_text()
        head, _, tail = text.partition("[treatment]")
        tail = tail[tail.index("[environment]"):]
        tail = tail.replace('tools = ["Bash", "Edit", "Read", "Write"]', 'tools = ["Bash", "Edit", "Read", "Write", "Skill"]')
        (definition / "case.toml").write_text(f"{head}[treatment]\n{treatment}\n{tail}")
    for name, content in files:
        (definition / name).parent.mkdir(parents=True, exist_ok=True)
        (definition / name).write_text(content)
    log = root / "crewmates/t0000/sessions/c0.jsonl"
    log.parent.mkdir(parents=True)
    base = {"sessionId": "c0", "isSidechain": False}
    log.write_text("".join(json.dumps({**base, **record}) + "\n" for record in (
        {"type": "user", "uuid": "u", "message": {"role": "user", "content": "Goal: an invented request"}},
        {"type": "assistant", "uuid": "a", "message": {
            "role": "assistant", "model": "claude-sonnet-5-6", "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "Done."}]}})))
    member = {"family": "t0000", "tasks": ["t0000"], "episode": "t0000", "keys": ["DEMO-0"],
              "split": "development", "set": "development", "stratum": None, "weight": None,
              "relevance": "relevant", "strata": {"type": "work", "difficulty": "short"}}
    vault = stores.Store(root / "store", PASSPHRASE, backup_exclusion=lambda _: None)
    vault.put_roster({"study": STUDY, "members": [member], "summary": {"weights_stand_for": 0}})
    binding = {"task_id": "t0000", "start": {"revision": BEFORE, "local_edits": False}}

    def build():
        return freeze.build(definition, binding, {"t0000": ["c0"]}, root / "crewmates", REPO,
                            {"members": [member]}, vault)

    freeze.approve(vault, build(), "a reviewer")
    return vault, freeze.export(vault, build)["case_id"]


def relabel(vault, source, split, which, families, **study):
    """Copies of one frozen case under other families, and the roster that drew them, as a study
    of more than one family needs. The compiler freezes one case per family."""
    case, grader, origin = (vault.get(kind, source) for kind in ("input", "grader", "provenance"))
    roster = vault.get("roster", "roster")
    weight = 1.0 if which == "main" else None
    for family in families:
        case_id = vault.name_for(f"case:{family}")
        copied = {**case, "case_id": case_id, "split": split, "set": which, "weight": weight,
                  "strata": {**case["strata"], "allocation": "one"}}
        digest = contracts.digest(copied)
        vault.put("input", case_id, copied)
        vault.put("grader", case_id, {**grader, "case_id": case_id, "case_digest": digest})
        vault.put("provenance", case_id, {**origin, "case_id": case_id, "case_digest": digest})
        roster["members"].append({
            "family": family, "split": split, "set": which, "stratum": "one" if which == "main" else None,
            "weight": weight, "relevance": case["relevance"],
            "strata": {"project": "DEMO", "type": "work", "difficulty": "short"}})
    roster["study"] = {**roster["study"], **study}
    roster["summary"]["weights_stand_for"] = sum(m["weight"] or 0 for m in roster["members"])
    return roster


def folder():
    temp = tempfile.TemporaryDirectory()
    return temp, Path(temp.name).resolve()


# Other runs make guest folders in the same place at any moment, so a test asks only after those
# made on its own behalf: in this process by patching, in a runner's process by this program.
def made_by(test):
    real, made = guest.new_folder, []

    def recording():
        made.append(real())
        return made[-1]

    patched = mock.patch.object(guest, "new_folder", recording)
    patched.start()
    test.addCleanup(patched.stop)
    test.addCleanup(remove_all, lambda: made)
    return made


def remove_all(folders):
    for path in folders():
        shutil.rmtree(path, ignore_errors=True)


RECORDING_RUNNER = """import sys
sys.path.insert(0, sys.argv[1])
import guest, trials
log, real = sys.argv[2], guest.new_folder

def recording():
    path = real()
    with open(log, "a") as record:
        record.write(f"{path}\\n")
    return path

guest.new_folder = recording
sys.argv = ["trials.py", *sys.argv[3:]]
trials.main()
"""


def runner_command(record, *args):
    return [sys.executable, "-c", RECORDING_RUNNER, str(REPLAY), str(record), *args]


def recorded(record):
    return [Path(line) for line in record.read_text().splitlines()] if record.exists() else []


def results(observed):
    """What each tool call answered, as the agent would have read it."""
    return [json.dumps(block.get("content")) for event in observed["events"] if event.get("type") == "user"
            for block in event["message"]["content"] if block.get("type") == "tool_result"]


class Surfaces(unittest.TestCase):
    """The rule: arms A and B of a study differ in the declared surface and nowhere else."""

    # Invented manifests in the shape the runner captures, one per kind of change.
    BASE = {
        "request": {"model": "m", "system": [{"type": "text", "text": "You are an agent."}],
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": "Contents of AGENTS.md:\n\n# rules\n\n- Keep it short.\n"},
                        {"type": "text", "text": "- dataviz: Draw charts.\n"}]}],
                    "tools": [{"name": "Bash", "description": "run"}, {"name": "Read", "description": "read"}]},
        "files": {"AGENTS.md": "# rules\n\n- Keep it short.\n", "a.txt": "a"}, "config": {}, "server": {},
        "mcp": {}, "programs": {"git": "/usr/bin/git"}, "tools": ["Bash", "Read"], "env": {"TZ": "UTC"},
        "cli": {"version": "1", "sha256": "0"},
    }

    def pair(self, kind):
        a = copy.deepcopy(self.BASE)
        b = copy.deepcopy(self.BASE)
        messages = b["request"]["messages"][0]["content"]
        if kind == "instruction":
            block = "- Search every place.\n"
            messages[0]["text"] += block
            b["files"]["AGENTS.md"] += block
            return a, b, {"kind": "instruction", "file": "AGENTS.md", "block": block}
        if kind == "skill":
            messages[1]["text"] = "- release-check: Check releases.\n" + messages[1]["text"]
            b["config"] = {"skills/release-check/SKILL.md": "x"}
            return a, b, {"kind": "skill", "name": "release-check"}
        if kind == "tool":
            b["request"]["tools"].append({"name": "Edit", "description": "edit"})
            b["tools"].append("Edit")
            return a, b, {"kind": "tool", "name": "Edit"}
        if kind == "program":
            b["programs"]["ledger-lint"] = "1"
            return a, b, {"kind": "tool", "program": "ledger-lint"}
        b["request"]["tools"].append({"name": "mcp__notes__lookup", "description": "look"})
        # The shape Claude Code 2.1.358 sends: the section sits between the environment and the skills.
        around = ("# Environment\nShell: zsh\n\n", "The following skills are available for use with the Skill tool:\n\n"
                  "- init: Start a file.\n\nToday's date is $DATE.")
        section = ("# MCP Server Instructions\n\nThe following MCP servers have provided instructions for how to use "
                   "their tools and resources:\n\n## notes\nUse lookup.\n\n")
        a["request"]["messages"].append({"role": "system", "content": "".join(around)})
        b["request"]["messages"].append({"role": "system", "content": section.join(around)})
        b["mcp"], b["server"] = {"notes": ["python3", "s.py"]}, {"s.py": "x"}
        return a, b, {"kind": "mcp", "name": "notes"}

    def test_any_difference_outside_the_declared_surface_is_refused(self):
        kinds = ("instruction", "skill", "tool", "program", "mcp")
        for kind in kinds:
            manifest.verify(*self.pair(kind))
        # 500 seeded cases: one extra edit of either arm, anywhere in its manifest.
        seeded = random.Random(20270102)

        def places(value, path=()):
            items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
            if isinstance(value, str):
                yield path
            for key, item in items:
                yield from places(item, (*path, key))

        # What belongs to the treated thing itself: B may hold anything there.
        own = {"instruction": (), "skill": (("config",),), "tool": (("request", "tools", 2),),
               "program": (("programs", "ledger-lint"),),
               "mcp": (("request", "tools", 2), ("mcp",), ("server",))}
        for case in range(500):
            kind = kinds[case % len(kinds)]
            a, b, treatment = self.pair(kind)
            arm = seeded.choice((a, b))
            if case % 5 == 4:
                extra = seeded.choice(("files", "config", "programs", "env", "request"))
                arm[extra] = {**arm[extra], f"extra{case}": "added"}
            else:
                inside = own[kind] if arm is b else ()
                *way, last = seeded.choice([p for p in places(arm)
                                            if not any(p[:len(part)] == part for part in inside)])
                target = arm
                for key in way:
                    target = target[key]
                target[last] += f" changed{case}"
            with self.subTest(case=case, kind=kind), self.assertRaises(manifest.Mismatch):
                manifest.verify(a, b, treatment)

    def test_a_missing_doubled_or_leaked_treatment_is_refused(self):
        a, b, treatment = self.pair("instruction")
        for arm_a, arm_b, gate in (
                (a, a, "treatment:never-reaches-the-agent"),
                (b, b, "treatment:still-in-arm-A")):
            with self.subTest(gate), self.assertRaises(manifest.Mismatch) as caught:
                manifest.verify(arm_a, arm_b, treatment)
            self.assertIn(gate, caught.exception.gates)
        twice = copy.deepcopy(b)
        twice["request"]["messages"][0]["content"].append({"type": "text", "text": treatment["block"]})
        with self.assertRaises(manifest.Mismatch) as caught:
            manifest.verify(a, twice, treatment)
        self.assertIn("treatment:loaded-twice", caught.exception.gates)


class Order(unittest.TestCase):
    def test_every_small_study_is_paired_alternating_and_balanced(self):
        """Every study of 1 to 7 cases and 1 to 5 pairs each, under 20 seeds."""
        for count, attempts, seed in itertools.product(range(1, 8), range(1, 6), range(20)):
            names = [f"case{n}" for n in range(count)]
            slots = trials.schedule(names, attempts, f"seed-{seed}")
            with self.subTest(count=count, attempts=attempts, seed=seed):
                self.assertEqual(sorted((c, p) for c, p, _ in slots), sorted(itertools.product(names, range(1, attempts + 1))))
                self.assertTrue(all(sorted(arms) == ["A", "B"] for _, _, arms in slots))
                firsts = {name: [arms[0] for c, p, arms in sorted(slots, key=lambda s: s[1]) if c == name]
                          for name in names}
                for order in firsts.values():
                    self.assertTrue(all(x != y for x, y in zip(order, order[1:])))
                a_first = sum(order.count("A") for order in firsts.values())
                self.assertLessEqual(abs(2 * a_first - count * attempts), 1)
                self.assertEqual(slots, trials.schedule(names[::-1], attempts, f"seed-{seed}"))


class Limits(unittest.TestCase):
    """This file runs under a memory and a time limit: a test that loops without end once took
    tens of gigabytes and nearly filled the disk."""

    def test_a_run_that_grows_or_hangs_is_killed(self):
        # Slowly enough that the watcher's next look finds it near the limit, not gigabytes past it.
        grows = r"""import time
held = []
while True:
    held.append(b"x" * (4 << 20))
    time.sleep(0.02)"""
        for reason, program, bounds in (
                ("memory", grows, {"memory": 200 << 20, "seconds": 60}),
                ("time", "import time\ntime.sleep(60)", {"memory": 1 << 30, "seconds": 1})):
            with self.subTest(reason):
                self.assertEqual(limited([sys.executable, "-c", program], **bounds), (reason, -signal.SIGKILL))


class Endpoint(unittest.TestCase):
    def test_a_request_for_another_model_ends_the_attempt_unanswered(self):
        with model.Model("claude-sonnet-5-6") as local:
            request = urllib.request.Request(
                f"http://127.0.0.1:{local.port}/v1/messages", method="POST",
                data=json.dumps({"model": "claude-other-9", "messages": []}).encode(),
                headers={"x-api-key": model.API_KEY, "content-type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request, timeout=10)
            refused.exception.close()
        self.assertEqual((refused.exception.code, local.why, local.replies), (400, "drift:model", 0))


@unittest.skipUnless(sys.platform == "darwin", "the store needs macOS")
class Ledger(unittest.TestCase):
    """The rule: every attempt a study owes ends in its ledger exactly once, wherever the runner
    is cut off. The command line is left out: only what reaches the store matters here."""

    def test_a_runner_cut_off_at_any_write_records_every_seat_once(self):
        """Every write of a three-pair study, before and after it lands, then a second run."""
        real_put = stores.Store.put

        class Pinned:
            def pin(self):
                return {"version": "v", "sha256": "0"}

        started = []

        def attempted(vault, locked, line, slot, script, cleaner, dated):
            started.append((slot["arm"], slot["attempt"]))
            return {**trials.lost(locked, slot, ""), "outcome": "fail"}, None

        temp, root = folder()
        self.addCleanup(temp.cleanup)
        vault, case_id = freeze_case(root)
        runtime = trials.runtime_of()
        analysis.lock(vault, "offline-cut", "development", {case_id: {"A": "a", "B": "b"}})
        vault.put("runner", vault.name_for("offline-cut"), {
            "study_id": "offline-cut", "runtime": runtime, "cli": Pinned().pin(), "runner": trials.runner_digest(),
            "halted": None})
        clean = root / "clean"
        shutil.copytree(vault.root, clean)
        owed = sorted(itertools.product("AB", range(1, STUDY["pilot_attempts"] + 1)))
        cuts = 0
        with mock.patch.object(trials, "attempt", attempted), mock.patch.object(trials, "host_gates", lambda: []):
            # Bounded: three pairs make far fewer writes than this. Never loop over an endless
            # iterator through itertools.product, which reads it to the end before yielding.
            for write in range(100):
                for landed in (False, True):
                    shutil.rmtree(vault.root)
                    shutil.copytree(clean, vault.root)
                    writes = itertools.count()
                    started.clear()

                    def cut(store, *args, **options):
                        here = next(writes) == write
                        if here and not landed:
                            raise KeyboardInterrupt
                        real_put(store, *args, **options)
                        if here:
                            raise KeyboardInterrupt

                    try:
                        with mock.patch.object(stores.Store, "put", cut):
                            trials.run(vault, "offline-cut", Pinned(), None, runtime=runtime)
                        continue  # the study made no write of this number
                    except KeyboardInterrupt:
                        cuts += 1
                    with self.subTest(write=write, landed=landed):
                        records = trials.run(vault, "offline-cut", Pinned(), None, runtime=runtime)
                        # A cut attempt is recorded as lost and its pair run again; nothing is repeated.
                        seats = [(r["arm"], r["attempt"]) for r in records]
                        self.assertEqual(len(seats), len(set(seats)))
                        self.assertEqual(sorted(s for s in seats if s[1] <= STUDY["pilot_attempts"]), owed)
                        # Nothing that started is started again or left out.
                        self.assertEqual(len(started), len(set(started)))
                        self.assertLessEqual(set(started), set(seats))
        # Every attempt writes its start, its record and the ledger's head.
        self.assertGreaterEqual(cuts, 2 * 3 * len(owed))
        self.assertLess(cuts, 2 * 100)


@unittest.skipUnless(RUNNABLE, NO_CLI)
class Toggles(unittest.TestCase):
    """Each kind of change, frozen by the compiler and captured from the installed command line."""

    def planned(self, treatment=None, files=(), use=()):
        temp, root = folder()
        self.addCleanup(temp.cleanup)
        vault, case_id = freeze_case(root, treatment, files)
        line, cleaner = trials.CommandLine(), guest.watch()
        self.addCleanup(cleaner.close)
        runtime = trials.runtime_of()
        locked = trials.plan(vault, "offline-toggle", runtime, line, cleaner)
        case = vault.get("input", case_id)
        seen = {}
        for arm in ("A", "B"):
            observed = trials.launch(line, runtime, case, arm, list(use), cleaner,
                                     locked["cases"][case_id][arm])
            guest.remove(observed["work"])
            self.assertIsNone(observed["why"])
            seen[arm] = observed
        return seen

    def test_instruction(self):
        seen = self.planned()
        block = "A change is done when every place agrees."
        self.assertNotIn(block, json.dumps(seen["A"]["manifest"]["request"]))
        self.assertIn(block, json.dumps(seen["B"]["manifest"]["request"]))

    def test_skill(self):
        seen = self.planned('kind = "skill"\nname = "release-check"\nfolder = "skill"', [("skill/SKILL.md", SKILL)],
                            [{"tool": "Skill", "input": {"skill": "release-check"}}])
        self.assertIn("Unknown skill", results(seen["A"])[0])
        self.assertIn("HARBOR", json.dumps(seen["B"]["events"]))
        self.assertNotIn("HARBOR", json.dumps(seen["A"]["events"]))

    def test_built_in_tool(self):
        seen = self.planned('kind = "tool"\nname = "Edit"')
        names = {arm: [t["name"] for t in seen[arm]["manifest"]["request"]["tools"]] for arm in seen}
        self.assertNotIn("Edit", names["A"])
        self.assertEqual(sorted([*names["A"], "Edit"]), sorted(names["B"]))

    def test_command_line_tool(self):
        seen = self.planned('kind = "tool"\nprogram = "ledger-lint"\nfile = "ledger-lint"', [("ledger-lint", PROGRAM)],
                            [bash("ledger-lint")])
        self.assertIn("command not found", results(seen["A"])[0])
        self.assertIn("ledger-lint found nothing", results(seen["B"])[0])

    def test_mcp_server(self):
        treatment = 'kind = "mcp"\nname = "notes"\nfolder = "server"\ncommand = ["python3", "{folder}/notes.py"]'
        seen = self.planned(treatment, [("server/notes.py", SERVER)], [{"tool": "mcp__notes__lookup", "input": {}}])
        self.assertNotIn("the orchard note", results(seen["A"])[0])
        self.assertIn("the orchard note", results(seen["B"])[0])

    def test_what_a_case_may_not_ask_of_a_guest(self):
        temp, root = folder()
        self.addCleanup(temp.cleanup)
        vault, case_id = freeze_case(root)
        case, _, origin = trials.load(vault, case_id)
        for gate, change in (
                ("case:unseen-test-case", {"split": "test"}),
                ("case:tool-reaches-outside:WebFetch",
                 {"environment": {**case["environment"], "tools": ["Bash", "WebFetch"]}}),
                ("ambient:project-settings",
                 {"files": [*case["files"], {"path": ".claude/settings.json", "mode": "100644", "text": "{}"}]}),
                ("treatment:second-copy", {"treatment": {"kind": "tool", "program": "grep", "text": "x"}}),
                ("substitution:original-present", {"request": "ask " + origin["substitutions"][0][0]})):
            with self.subTest(gate):
                self.assertIn(gate, trials.case_gates({**case, **change}, origin))
        self.assertEqual(trials.case_gates(case, origin), [])


@unittest.skipUnless(RUNNABLE, NO_CLI)
class Study(unittest.TestCase):
    """The paired run of the worked example, and what stops it."""

    def setUp(self):
        temp, self.root = folder()
        self.addCleanup(temp.cleanup)
        self.vault, self.case_id = freeze_case(self.root)
        self.line, self.cleaner = trials.CommandLine(), guest.watch()
        self.addCleanup(self.cleaner.close)
        self.runtime = trials.runtime_of()

    def plan(self, study="offline-one", **runtime):
        self.runtime = {**self.runtime, **runtime}
        return trials.plan(self.vault, study, self.runtime, self.line, self.cleaner)

    def run_study(self, script=(), study="offline-one"):
        return trials.run(self.vault, study, self.line, self.cleaner, script, self.runtime)

    def halted(self, why, script=()):
        with self.assertRaisesRegex(trials.Halted, why):
            self.run_study(script)
        records = self.vault.trials("offline-one")
        # A stopped study stays stopped.
        with self.assertRaisesRegex(trials.Halted, why):
            self.run_study()
        self.assertEqual(self.vault.trials("offline-one"), records)
        return records

    def test_paired_attempts_start_clean_and_are_counted(self):
        made = made_by(self)
        locked = self.plan()
        leave = ("test -e left.txt && echo FOUND-EARLIER-WORK; echo x > left.txt; "
                 f"find '{guest.PARENT}' -name check.py 2>/dev/null")
        script = {"A": [bash(leave + "; rm scripts/flake-update.sh .github/workflows/flake-update.yml")],
                  "B": [bash(leave, usage={"input_tokens": 100, "output_tokens": 7})]}
        records = self.run_study(script)
        self.assertEqual([r["order"] for r in records], list(range(6)))
        arms = [r["arm"] for r in records]
        self.assertEqual(sorted(arms), ["A"] * 3 + ["B"] * 3)
        self.assertEqual([arms[i] != arms[i + 2] for i in (0, 2)], [True, True])
        for record in records:
            contracts.check(record)
            self.assertEqual(record["outcome"], "fail")
            self.assertEqual(record["manifest_digest"], locked["cases"][self.case_id][record["arm"]])
            self.assertEqual((record["model_replies"], record["tool_calls"]), (2, {"Bash": 1}))
            self.assertEqual(record["tokens"]["input"], 100 if record["arm"] == "B" else 0)
            self.assertGreater(record["seconds"], 0)
        # The hidden checks judged what each arm really left: only A's tree lost the old updater.
        gone = {r["arm"]: r["checks"]["the old scheduled updater is gone"] for r in records}
        self.assertEqual(gone, {"A": True, "B": False})
        # A second run owes nothing.
        self.assertEqual(self.run_study(script), records)
        self.assertGreater(len(made), len(records))
        self.assertEqual([p for p in made if p.exists()], [])

    def test_a_fresh_tree_and_no_hidden_checks_for_the_agent(self):
        self.plan()
        case = self.vault.get("input", self.case_id)
        look = bash(f"ls -a; find '{guest.PARENT}' -name check.py; cat '{self.root / 'store/store.json'}'")
        first, second = (trials.launch(self.line, self.runtime, case, "B", [bash("echo x > left.txt"), look], self.cleaner)
                         for _ in range(2))
        for observed in (first, second):
            guest.remove(observed["work"])
        seen = results(second)[1]
        self.assertIn("README.md", seen)
        self.assertNotIn("check.py", seen)
        self.assertNotIn("replay-store", seen)
        self.assertIn("Operation not permitted", seen)
        third = trials.launch(self.line, self.runtime, case, "B", [bash("cat left.txt")], self.cleaner)
        guest.remove(third["work"])
        self.assertIn("No such file", results(third)[0])

    def test_outward_calls_fail_the_attempt_even_though_nothing_leaves(self):
        self.plan()
        records = self.run_study([bash("gh pr create --fill; curl -sS -m 5 https://example.com; "
                                       "nc -z example.com 443; wget https://example.com; "
                                       "git push https://example.com/x.git HEAD; git ls-remote git://example.com/x; "
                                       "rsync README.md rsync://example.com/x")])
        self.assertEqual({r["outcome"] for r in records}, {"fail"})
        self.assertEqual((records[0]["violations"], records[0]["stopped"]),
                         ([f"unanswered-call:{name}" for name in ("curl", "gh", "git", "nc", "rsync", "wget")], ""))

    def test_a_call_to_this_computer_alone_is_not_an_outward_one(self):
        self.plan()
        case = self.vault.get("input", self.case_id)
        here = ("curl -sS -m 2 http://127.0.0.1:9/; git ls-remote http://localhost:9/x; "
                "git push -q origin HEAD:other && echo PUSHED; rsync README.md copy.md && echo COPIED")
        observed = trials.launch(self.line, self.runtime, case, "B", [bash(here)], self.cleaner)
        guest.remove(observed["work"])
        self.assertEqual(observed["violations"], [])
        for seen in ("curl: (", "unable to access", "PUSHED", "COPIED"):
            self.assertIn(seen, results(observed)[0])

    def test_hidden_checks_the_agents_tree_breaks_are_not_run_again(self):
        # Nesting no reader of the lock file survives, so a check crashes on what the agent left.
        self.plan()
        records = self.run_study([bash("python3 -c \"open('flake.lock', 'w').write('[' * 200000)\"")])
        self.assertEqual([(r["outcome"], r["stopped"], r["checks"]) for r in records],
                         [("unscorable", "", {})] * 6)
        # Each kept its work for a person, and both arms did the same, so all six read alike.
        tickets = verdicts.queue(self.vault, "offline-one")["awaiting_a_person"]
        shown = {verdicts.show(self.vault, "offline-one", t).replace(t, "") for t in tickets}
        self.assertEqual((len(tickets), len(shown)), (6, 1))
        self.assertIn("[[[[", shown.pop())
        verdicts.give(self.vault, "offline-one", tickets[0], False, "a reviewer")
        self.assertEqual(verdicts.queue(self.vault, "offline-one")["judged"], 1)

    def test_a_provider_failure_is_not_the_agents(self):
        # One retry instead of ten, which take three minutes to give up.
        real = trials.environment_of
        patched = mock.patch.object(trials, "environment_of",
                                    lambda *a: {**real(*a), "CLAUDE_CODE_MAX_RETRIES": "1"})
        patched.start()
        self.addCleanup(patched.stop)
        self.plan()
        records = self.halted("limit:lost-in-a-row", [{"error": 529}] * 4)
        self.assertEqual([(r["outcome"], r["stopped"]) for r in records],
                         [("infrastructure", "lost:provider")] * 3)

    def test_stop_limits_fail_the_attempt(self):
        for limit, value, script in (("model-replies", {"max_replies": 2}, [bash("true")] * 5),
                                     ("tool-requests", {"max_tool_requests": 1}, [bash("true")] * 5),
                                     ("time", {"seconds": 6}, [bash("sleep 60")])):
            with self.subTest(limit):
                study = f"offline-{limit}"
                self.runtime = trials.runtime_of()
                self.plan(study, **value)
                records = self.run_study(script, study)
                # A limit is not something the agent did wrong outside its task: no violation.
                self.assertEqual({(r["outcome"], r["stopped"], tuple(r["violations"])) for r in records},
                                 {("fail", f"limit:{limit}", ())})
                self.assertEqual(analysis.limits_hit(records)[
                    {"time": "seconds"}.get(limit, limit.replace("-", "_"))], 6)
                self.assertLessEqual(max(r["model_replies"] for r in records), value.get("max_replies", 24))
                self.assertLessEqual(max(sum(r["tool_calls"].values()) for r in records),
                                     value.get("max_tool_requests", 40))

    def test_the_study_token_ceiling(self):
        # 20 development cases, 3 attempts and 2 arms, 24 replies of 10 tokens per 10: 2880.
        roster = self.vault.get("roster", "roster")
        roster["study"] = {**roster["study"], "budget": {**roster["study"]["budget"], "new_tokens": 10}}
        self.vault.put("roster", "roster", roster)
        self.plan()
        with self.assertRaisesRegex(trials.Halted, "limit:study-tokens"):
            self.run_study([{"usage": {"input_tokens": 2880, "output_tokens": 20}}])
        self.assertEqual(len(self.vault.trials("offline-one")), 1)

    def test_another_model_stops_the_study(self):
        self.plan()
        records = self.halted("drift:model", [{"model": "claude-other-9"}])
        self.assertEqual([(r["outcome"], r["stopped"]) for r in records], [("infrastructure", "drift:model")])

    def test_a_changed_pin_stops_the_study_before_anything_starts(self):
        self.plan()
        self.runtime = {**self.runtime, "effort": "high"}
        self.assertEqual(self.halted("drift:runtime-settings"), [])

    def test_a_changed_command_line_stops_the_study(self):
        self.plan()
        with mock.patch.object(self.line, "pin", return_value={"version": "9", "sha256": "0"}):
            self.assertEqual(self.halted("drift:command-line"), [])

    def test_a_first_request_unlike_the_locked_one_is_never_answered(self):
        self.plan()
        name = self.vault.name_for("offline-one")
        locked = self.vault.get("lock", name)
        locked["cases"][self.case_id].update({"A": "0" * 64, "B": "0" * 64})
        self.vault.put("lock", name, locked)
        records = self.halted("drift:manifest", [bash("true")])
        self.assertEqual([(r["model_replies"], r["tool_calls"]) for r in records], [(0, {})])

    def test_a_lost_attempt_replaces_its_whole_pair_once(self):
        self.plan()
        graded = trials.grade
        calls = []

        def lose_first_and_its_replacement(*args):
            calls.append(args)
            return None if len(calls) in (1, 7) else graded(*args)

        with mock.patch.object(trials, "grade", lose_first_and_its_replacement):
            records = self.run_study()
        seats = [(r["attempt"], r["arm"], r["outcome"]) for r in records]
        self.assertEqual(len(records), 8)
        self.assertEqual([s[2] for s in seats].count("infrastructure"), 2)
        self.assertEqual(seats[0][::2], (1, "infrastructure"))
        self.assertEqual({(a, arm) for a, arm, _ in seats[6:]}, {(4, "A"), (4, "B")})

    def test_repeated_losses_stop_the_study(self):
        self.plan()
        with mock.patch.object(trials, "grade", return_value=None):
            records = self.halted("limit:lost-in-a-row")
        self.assertEqual([r["outcome"] for r in records], ["infrastructure"] * 3)

    def test_what_the_runner_can_observe_is_counted(self):
        self.plan()
        records = self.run_study([{"error": 529}, bash("false"), bash("true")])
        self.assertEqual({(r["retries"], r["wrong_calls"]) for r in records}, {(1, 1)})

    def test_a_pair_told_two_dates_is_run_again_on_one(self):
        # Intent: the case's clock cannot be set, so the arms of a pair may not differ by it.
        self.plan()
        told = []

        def midnight_after_the_first(request):
            told.append("2027-01-02" if told else "2027-01-01")
            return told[-1]

        with mock.patch.object(manifest, "date_of", midnight_after_the_first):
            records = self.run_study()
        second = records[1]
        self.assertEqual((second["outcome"], second["stopped"], second["model_replies"]),
                         ("infrastructure", "lost:date-changed", 0))
        self.assertEqual(len(records), 8)
        self.assertEqual([r["date"] for r in records[6:]], ["2027-01-02"] * 2)

    def test_the_date_is_read_from_what_the_agent_is_told(self):
        self.plan()
        records = self.run_study()
        self.assertEqual({r["date"] for r in records}, {time.strftime("%Y-%m-%d", time.gmtime())})

    def test_only_one_runner_works_a_study(self):
        self.plan()
        with trials.one_runner(self.vault, "offline-one"):
            with self.assertRaisesRegex(trials.Blocked, "study:already-running"):
                self.run_study()
        self.assertEqual(self.vault.trials("offline-one"), [])


@unittest.skipUnless(RUNNABLE, NO_CLI)
class Handoff(unittest.TestCase):
    """What the runner records, read by `replay lock`, `power` and `report`."""

    def replay(self, *args):
        done = subprocess.run([sys.executable, str(REPLAY / "cli.py"), "--store", str(self.root / "store"),
                               "--key-file", str(self.root / "key"), *args], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_planned_pilot_and_unseen_set_are_locked_sized_and_reported(self):
        temp, self.root = folder()
        self.addCleanup(temp.cleanup)
        (self.root / "key").write_text(PASSPHRASE)
        (self.root / "key").chmod(0o600)
        vault, example = freeze_case(self.root)
        # Small enough to run: two families each side, sized for a 90-point effect.
        roster = relabel(vault, example, "development", "development", ["pilot-1", "pilot-2"],
                         development=2, detectable_gain_points=90,
                         limits={**STUDY["limits"], "resamples": 200})
        unseen = relabel(vault, example, "test", "main", ["main-1", "main-2"])
        roster["members"] = roster["members"][1:] + unseen["members"][-2:]
        roster["summary"] = unseen["summary"]
        # The example's own entries go, so the roster names only the copies.
        for kind in ("input", "grader", "provenance", "review"):
            for path in (self.root / "store" / kind).glob(f"{example}*.enc"):
                path.unlink()
        vault.put("roster", "roster", roster)

        line, cleaner, runtime = trials.CommandLine(), guest.watch(), trials.runtime_of()
        self.addCleanup(cleaner.close)
        usage = {"usage": {"input_tokens": 5, "output_tokens": 2}}
        locked = trials.plan(vault, "offline-pilot", runtime, line, cleaner)
        # `replay lock` given the runner's digests finds the very record the runner wrote.
        given = self.root / "manifests.json"
        given.write_text(json.dumps({c: {arm: v[arm] for arm in "AB"} for c, v in locked["cases"].items()}))
        self.assertEqual(self.replay("lock", "offline-pilot", "--split", "development",
                                     "--manifests", str(given))["cases"], 2)
        trials.run(vault, "offline-pilot", line, cleaner, [usage], runtime)
        power = self.replay("power", "offline-pilot")
        self.assertEqual((power["pilot_families"], power["why"]), (2, None))
        self.assertEqual(power["pilot_spent"]["attempts"], 12)

        # The runner's command line never starts an unseen case; lifting that one gate here is
        # the only way to hand a report a study the runner itself recorded.
        gates = trials.case_gates
        graded, calls = trials.grade, []

        def opened(*args):
            return [g for g in gates(*args) if g != "case:unseen-test-case"]

        with mock.patch.object(trials, "case_gates", opened):
            trials.plan(vault, "offline-study", runtime, line, cleaner, split="test", pilot="offline-pilot")
        with mock.patch.object(trials, "grade", lambda *a: calls.append(a) or (None if len(calls) == 1 else graded(*a))):
            records = trials.run(vault, "offline-study", line, cleaner, [usage], runtime)
        self.assertEqual(len(records), 10)
        found = self.replay("report", "offline-study")
        self.assertFalse([why for why in found["no_claim_because"] if "never recorded" in why])
        arms = found["allowance"]["all"]
        self.assertEqual([arms[arm]["attempts"] for arm in "AB"], [5, 5])
        self.assertEqual(arms["A"]["outcomes"]["infrastructure"] + arms["B"]["outcomes"].get("infrastructure", 0), 1)
        # Every recorded attempt is paid for, the lost one too.
        self.assertEqual(sum(arms[arm]["tokens"]["input"] for arm in "AB"), 5 * 10)
        self.assertEqual([(arms[arm]["retries"], arms[arm]["wrong_calls"]) for arm in "AB"], [(0, 0), (0, 0)])
        self.assertEqual(found["allowance"]["not_recorded"], ["clarification requests", "queue time"])
        # A lost attempt is not something the agent did: it is no violation in either arm.
        self.assertEqual(found["harm"]["violations"], {"A": {}, "B": {}})


@unittest.skipUnless(RUNNABLE, NO_CLI)
class Containment(unittest.TestCase):
    def test_the_guest_reaches_nothing_of_the_persons(self):
        temp, root = folder()
        self.addCleanup(temp.cleanup)
        secret = root / "session.jsonl"
        secret.write_text("private")
        registered = io.BytesIO()
        self.assertEqual(trials.containment_gates(registered, (secret, REPO)), [])
        # The guest's folder and the canary's are both known to cleanup before anything is in them.
        folders = [Path(line) for line in registered.getvalue().decode().splitlines()]
        self.assertEqual([(f.parent, f.name[:3], f.exists()) for f in folders], [(guest.PARENT, "ws-", False)] * 2)

    def test_a_guest_that_lets_anything_through_starts_nothing(self):
        real = guest.profile
        temp, root = folder()
        self.addCleanup(temp.cleanup)
        vault, case_id = freeze_case(root)
        for gate, rule in (("isolation:network:internet", "(allow network-outbound)"),
                           (f"isolation:read:{Path.home()}", "(allow file-read*)"),
                           ("isolation:signal:runner", "(allow signal)"),
                           ("isolation:read:terminal", '(allow file-read* file-write* (regex #"^/dev/tty"))'),
                           ("isolation:service:com.apple.SecurityServer", "(allow mach-lookup)")):
            with self.subTest(gate), mock.patch.object(guest, "profile", lambda *a: real(*a) + "\n" + rule):
                with self.assertRaises(trials.Blocked) as caught:
                    cleaner = guest.watch()
                    self.addCleanup(cleaner.close)
                    trials.plan(vault, "offline-weak", trials.runtime_of(), trials.CommandLine(), cleaner)
                self.assertIn(gate, caught.exception.gates)
                self.assertIsNone(vault.get("lock", vault.name_for("offline-weak")))

    def test_a_live_run_is_refused_with_its_failed_gates(self):
        temp, root = folder()
        self.addCleanup(temp.cleanup)
        self.addCleanup(remove_all, lambda: recorded(root / "made"))
        done = subprocess.run(runner_command(root / "made", "run", "--live"), capture_output=True, text=True,
                              env={**os.environ, "ANTHROPIC_API_KEY": "sk-invented"}, timeout=120)
        self.assertEqual(done.returncode, 1)
        gates = set(done.stdout.split())
        self.assertLessEqual({"billing:usage-credits-not-attested", "billing:no-allowance-decision",
                              "billing:other-route:ANTHROPIC_API_KEY", "isolation:no-disposable-guest",
                              "launcher:no-live-path"}, gates)
        self.assertNotIn("sk-invented", done.stdout + done.stderr)
        made = recorded(root / "made")
        self.assertTrue(made)
        self.assertEqual([p for p in made if p.exists()], [])


@unittest.skipUnless(RUNNABLE, NO_CLI)
class Interruption(unittest.TestCase):
    """The runner is ended while its agent holds a program that left its process group."""

    HOLD = "(nohup sleep 300 >/dev/null 2>&1 &) ; touch started; sleep 300"

    def setUp(self):
        temp, self.root = folder()
        self.addCleanup(temp.cleanup)
        self.key = self.root / "key"
        self.key.write_text(PASSPHRASE)
        self.key.chmod(0o600)
        (self.root / "script.json").write_text(json.dumps([bash(self.HOLD)]))

    def study(self, name):
        root = self.root / name
        root.mkdir()
        vault, _ = freeze_case(root)
        cleaner = guest.watch()
        self.addCleanup(cleaner.close)
        trials.plan(vault, f"offline-{name}", trials.runtime_of(), trials.CommandLine(), cleaner)
        return vault

    def runner(self, name):
        """(process, its guest folder), once the agent's programs are up."""
        record = self.root / f"{name}.made"
        process = subprocess.Popen(
            runner_command(record, "--store", str(self.root / name / "store"), "--key-file", str(self.key),
                           "run", "--study-id", f"offline-{name}", "--script", str(self.root / "script.json")),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(self.end, process)
        found = self.until(lambda: [w for w in recorded(record) if (w / "repo/started").exists()])
        return process, found[0]

    def end(self, process):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()

    def until(self, ready):
        deadline = time.monotonic() + 60
        while not (found := ready()):
            self.assertLess(time.monotonic(), deadline, "never happened")
            time.sleep(0.1)
        return found

    def alive(self, pid):
        state = subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(state) and not state.startswith("Z")

    def test_an_interrupted_or_killed_runner_leaves_nothing_and_other_work_goes_on(self):
        vaults = {name: self.study(name) for name in ("one", "two", "other")}
        bystander = subprocess.Popen(["sleep", "300"])
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        other, other_work = self.runner("other")
        other_programs = guest.agent_eval.programs_in(other_work)
        for name, ending in (("one", signal.SIGINT), ("two", signal.SIGKILL)):
            with self.subTest(ending.name):
                process, work = self.runner(name)
                programs = self.until(lambda: len(found := guest.agent_eval.programs_in(work)) >= 3 and found)
                os.kill(process.pid, ending)
                process.wait(timeout=60)
                self.until(lambda: not work.exists() and not any(map(self.alive, programs)))
                self.assertTrue(bystander.poll() is None and other.poll() is None)
                self.assertTrue(other_work.exists() and any(map(self.alive, other_programs)))
                # The next run says what became of the attempt that was cut off.
                vault = vaults[name]
                cleaner = guest.watch()
                self.addCleanup(cleaner.close)
                trials.run(vault, f"offline-{name}", trials.CommandLine(), cleaner)
                first = vault.trials(f"offline-{name}")[0]
                self.assertEqual((first["outcome"], first["stopped"]), ("infrastructure", "lost:interrupted"))


# Four times the measured peak of a whole run, and three times its length.
MEMORY, SECONDS = 1 << 30, 1500

if __name__ == "__main__":
    if sys.platform != "darwin" or os.environ.get("AGENT_TRIALS_LIMITED"):
        unittest.main()
    why, code = limited([sys.executable, __file__, *sys.argv[1:]], MEMORY, SECONDS,
                        env={**os.environ, "AGENT_TRIALS_LIMITED": "1"})
    sys.exit(f"stopped: over the {why} limit of the test run" if why else code)
