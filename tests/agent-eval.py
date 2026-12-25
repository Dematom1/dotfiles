#!/usr/bin/env python3
"""Run with ./tests/agent-eval.py; needs macOS, whose sandbox the eval runs in.

Intent: a finished eval case leaves no program running, including shell loops the agent started.
On 2026-12-24 two loops outlived timed-out runs of shared-request-allowance by a day.
"""

import argparse
import contextlib
import importlib.util
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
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
        return agent_eval.run_once(case, env, REPO, args, 1, self.root / "results")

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


if __name__ == "__main__":
    unittest.main()
