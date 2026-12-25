#!/usr/bin/env python3
"""Run with ./tests/agent-eval.py; needs macOS, whose sandbox the eval runs in.

Intent: a finished eval case leaves no program running, including shell loops the agent started.
On 2026-12-24 two loops outlived timed-out runs of shared-request-allowance by a day.
Ending the eval itself in the middle of a case leaves no program and no case folder either: on
2026-12-25 Claude Code, both loops and the folder were still there after a SIGTERM.
"""

import argparse
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("agent_eval", REPO / "evals/agent/run.py")
agent_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent_eval)

# Starts shells the way Claude Code does: through the prefix program, each in its own session.
CLAUDE = f"""#!{sys.executable}
import json, os, subprocess, sys, time
sys.stdin.readline()
with open(os.path.join(os.path.dirname(__file__), "started"), "w") as started:
    started.write(f"{{os.getpid()}} {{os.path.dirname(os.environ['CLAUDE_CODE_SHELL_PREFIX'])}}")
for command in ("while true; do sleep 1; done", "cd /; while true; do sleep 1; done"):
    shell = subprocess.Popen([os.environ["CLAUDE_CODE_SHELL_PREFIX"], command], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with open(os.path.join(os.path.dirname(__file__), "loops"), "a") as loops:
        loops.write(f"{{shell.pid}}\\n")
time.sleep(1)
if os.path.exists(os.path.join(os.path.dirname(__file__), "never-answers")):
    time.sleep(60)
print(json.dumps({{"type": "result", "result": "Waiting for the limit to reset.", "num_turns": 1, "usage": {{}}}}), flush=True)
"""


def running(pid):
    """False once the process has ended, also while its parent has not collected it yet."""
    state = subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


class LeftoverPrograms(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.claude = self.root / "claude"
        self.claude.write_text(CLAUDE)
        self.claude.chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{self.root}:{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)
        self.addCleanup(self.kill_loops)

    def loops(self):
        recorded = self.root / "loops"
        return [int(pid) for pid in recorded.read_text().split()] if recorded.exists() else []

    def kill_loops(self):
        for pid in self.loops():
            with contextlib.suppress(ProcessLookupError):
                os.killpg(pid, signal.SIGKILL)

    def run_case(self, **changes):
        case = {**agent_eval.load_cases(["shared-request-allowance"])[0], **changes}
        env = agent_eval.tomllib.loads((REPO / "evals/agent/environment.toml").read_text())
        args = argparse.Namespace(model=None, profile=str(self.root), keep=False)
        return agent_eval.run_once(case, env, REPO, args, 1, self.root / "results", io.BytesIO())

    def assert_loops_ended(self):
        self.assertEqual(len(self.loops()), 2, "the stand-in agent did not start its loops")
        self.assertEqual([pid for pid in self.loops() if running(pid)], [])

    def test_loops_end_when_the_agent_has_answered(self):
        self.assertEqual(self.run_case()["status"], "done")
        self.assert_loops_ended()

    def test_loops_end_when_the_case_runs_out_of_time(self):
        (self.root / "never-answers").touch()
        self.assertEqual(self.run_case(timeout=3)["status"], "timeout")
        self.assert_loops_ended()

    def test_a_case_running_at_the_same_time_keeps_its_programs(self):
        # Cases run in parallel, each in its own folder beside the others.
        folders = [Path(tempfile.mkdtemp(prefix="ws-", dir="/private/tmp")) for _ in range(2)]
        for folder in folders:
            self.addCleanup(folder.rmdir)
        programs = []
        for folder in folders:
            program = subprocess.Popen(["/usr/bin/sandbox-exec", "-D", f"CASE={folder}", "-f",
                                        str(REPO / "evals/agent/sandbox.sb"), "/bin/sh", "-c", "echo ready; exec sleep 60"],
                                       cwd="/", stdout=subprocess.PIPE, text=True)
            self.addCleanup(program.stdout.close)
            self.addCleanup(program.wait)
            self.addCleanup(program.kill)
            self.assertEqual(program.stdout.readline(), "ready\n")
            programs.append(program)
        agent_eval.stop_programs(folders[0])
        self.assertEqual(programs[0].wait(timeout=5), -signal.SIGKILL)
        self.assertIsNone(programs[1].poll())


class RunningEval:
    """An eval of one case, in the middle of it: the agent waits and its two loops run."""

    def __init__(self, test, root, *options):
        root.mkdir()
        claude = root / "claude"
        claude.write_text(CLAUDE)
        claude.chmod(0o755)
        (root / "never-answers").touch()
        self.process = subprocess.Popen(
            [sys.executable, str(REPO / "evals/agent/run.py"), "run", "shared-request-allowance", "--runs", "1",
             "--profile", str(root), *options],
            env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "AGENT_EVAL_ROOT": str(root / "evals")},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
        test.addCleanup(self.process.stdout.close)
        test.addCleanup(self.end, root)
        loops = root / "loops"
        deadline = time.monotonic() + 30
        while not (loops.exists() and len(loops.read_text().split()) == 2):
            if time.monotonic() > deadline:
                test.fail("the stand-in agent did not start its loops")
            time.sleep(0.05)
        claude_pid, folder = (root / "started").read_text().split()
        self.folder = Path(folder)
        self.programs = [int(claude_pid), *map(int, loops.read_text().split())]
        test.assertTrue(self.folder.is_dir())
        test.assertEqual(self.left(), self.programs)

    def left(self):
        return [pid for pid in self.programs if running(pid)]

    def wait_for_cleanup(self):
        """Return once the eval and its helper have both ended: only they hold the output open."""
        self.process.communicate(timeout=15)

    def descendants(self):
        listed = subprocess.run(["ps", "-axo", "pid=,ppid="], check=True, capture_output=True, text=True).stdout
        parents = dict(map(int, line.split()) for line in listed.splitlines())
        found = [self.process.pid]
        for pid in found:
            found += [child for child, parent in parents.items() if parent == pid]
        return found[1:]

    def end(self, root):
        """Clear away what an eval that breaks the rule leaves."""
        self.process.kill()
        self.process.wait()
        started = (root / "started").read_text().split() if (root / "started").exists() else []
        loops = (root / "loops").read_text().split() if (root / "loops").exists() else []
        for pid in [*started[:1], *loops]:
            # macOS answers "not permitted" for a group whose last program has just ended.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(int(pid), signal.SIGKILL)
        if started:
            shutil.rmtree(started[1], ignore_errors=True)


class EvalEndedInTheMiddleOfACase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def assert_nothing_left(self, ended):
        ended.wait_for_cleanup()
        self.assertEqual(ended.left(), [])
        self.assertFalse(ended.folder.exists(), "the case folder is still there")

    def test_any_signal_leaves_no_program_and_no_folder(self):
        for ending in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGKILL):
            with self.subTest(ending.name):
                ended = RunningEval(self, self.root / ending.name)
                ended.process.send_signal(ending)
                self.assertEqual(ended.process.wait(timeout=5), -ending)
                self.assert_nothing_left(ended)

    def test_killing_every_descendant_too_leaves_no_folder(self):
        # Some tools end a command by killing its whole process tree.
        ended = RunningEval(self, self.root / "tree")
        for pid in [ended.process.pid, *ended.descendants()]:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        self.assert_nothing_left(ended)

    def test_keep_holds_on_to_the_folder_but_not_the_programs(self):
        ended = RunningEval(self, self.root / "keep", "--keep")
        bystander = RunningEval(self, self.root / "bystander")
        ended.process.terminate()
        ended.wait_for_cleanup()
        self.assertEqual(ended.left(), [])
        self.assertTrue(ended.folder.is_dir())
        self.assertEqual(bystander.left(), bystander.programs, "another eval lost its programs")


if __name__ == "__main__":
    unittest.main()
