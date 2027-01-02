#!/usr/bin/env python3
"""Run with ./tests/agent-replay.py; needs macOS (sandbox, openssl, ruby) and full git history.

Intent, from the ask and its approved plan: a case built from real agent work leaves this
computer nowhere and enters a study only clean. Privacy canaries, missing inputs, solution
leakage and sibling contamination block export; sampling is deterministic and split before
tuning; the store is encrypted and expires; the updater migration's old tree and a partial fix
fail its checks while a complete fix passes.

Session logs here are invented text in the two shapes the real logs have. The updater example
is the repository's own history.
"""

import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import tomllib
import unittest

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
REPLAY = REPO / "evals/replay"
EXAMPLE = REPLAY / "examples/updater-migration"
sys.path.insert(0, str(REPLAY))
import contracts  # noqa: E402
import freeze  # noqa: E402
import population  # noqa: E402
import privacy  # noqa: E402
import reader  # noqa: E402
import store as stores  # noqa: E402

DEFINITION = tomllib.loads((EXAMPLE / "case.toml").read_text())
BEFORE, FIXED = DEFINITION["source"]["revision"], DEFINITION["source"]["solution"]
STUDY = tomllib.loads((REPLAY / "study.toml").read_text())
PASSPHRASE = "a long passphrase for tests only"
TYPED = ("Please swap our nightly refresh job for the hosted bot and keep the five packages it was "
         "already allowed to move, then tell me what still mentions the old job.")
PAIRED = "call-without-result", "result-without-call", "duplicate-result"


def lines(records):
    return "".join(json.dumps(r) + "\n" for r in records)


def claude_log(conversation, request, calls=(("Bash", {"command": "git status"}),), answered=True, done=True):
    base = {"sessionId": conversation, "isSidechain": False}
    records = [{**base, "type": "user", "uuid": "u0", "timestamp": "2026-12-25T10:00:00Z",
                "message": {"role": "user", "content": request}}]
    for i, (name, given) in enumerate(calls):
        records.append({**base, "type": "assistant", "uuid": f"a{i}",
                        "message": {"role": "assistant", "model": "claude-sonnet-5-6", "stop_reason": "tool_use",
                                    "content": [{"type": "tool_use", "id": f"t{i}", "name": name, "input": given}]}})
        if answered:
            records.append({**base, "type": "user", "uuid": f"r{i}",
                            "message": {"role": "user", "content": [
                                {"type": "tool_result", "tool_use_id": f"t{i}", "content": "clean"}]}})
    records.append({**base, "type": "assistant", "uuid": "end",
                    "message": {"role": "assistant", "model": "claude-sonnet-5-6",
                                "stop_reason": "end_turn" if done else "tool_use",
                                "content": [{"type": "text", "text": "Done."}]}})
    return lines(records)


def pi_log(identity, request):
    return lines([
        {"type": "session", "id": identity, "timestamp": "2026-12-25T10:00:00Z", "cwd": "/Users/sam/x"},
        {"type": "message", "id": "1", "message": {"role": "user", "content": [{"type": "text", "text": request}]}},
        {"type": "message", "id": "2", "message": {"role": "assistant", "model": "gpt", "stopReason": "toolUse",
         "content": [{"type": "toolCall", "id": "c1", "name": "bash", "arguments": {"command": "ls"}}]}},
        {"type": "message", "id": "3", "message": {"role": "toolResult", "toolCallId": "c1", "content": []}},
        {"type": "message", "id": "4", "message": {"role": "assistant", "model": "gpt", "stopReason": "stop",
         "content": [{"type": "text", "text": "Listed."}]}},
    ])


TOPICS = ["boat", "harbor", "ledger", "orchard", "planner", "recipe", "signal", "ticket", "weather", "garden"]


def request(n):
    """Requests different enough to be different families."""
    word = TOPICS[n % len(TOPICS)]
    return " ".join(f"{word}{n}x{i}" for i in range(20))


def task(n, **extra):
    return {"task_id": f"t{n:04d}", "key": f"DEMO-{n}", "project_key": "DEMO", "parent_id": None,
            "kind": "work", "status": "done", "closed_reason": "merged", "branch": f"b/{n}",
            "model": "claude-sonnet-5-6", "provider": "anthropic", "created_at": 1_798_000_000_000 + n * 1000, **extra}


class Temp(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.sessions = self.temp / "crewmates"

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def log(self, task_id, conversation, text):
        return self.write(self.sessions / task_id / "sessions" / f"{conversation}.jsonl", text)

    def population(self, count, **per_task):
        tasks = {}
        for n in range(count):
            row = task(n, **per_task.get(f"n{n}", {}))
            tasks[row["task_id"]] = row
            self.log(row["task_id"], f"c{n}", claude_log(f"c{n}", request(n)))
        return tasks

    def open_store(self, **kwargs):
        return stores.Store(self.temp / "store", PASSPHRASE, **kwargs)


class Grading(Temp):
    def tree(self, name, revision):
        into = self.temp / name
        into.mkdir()
        archive = subprocess.run(["git", "-C", str(REPO), "archive", revision], capture_output=True, check=True)
        subprocess.run(["tar", "-x", "-C", str(into)], input=archive.stdout, check=True)
        return into

    def grade(self, after):
        grader = [{"path": "check.py", "text": (EXAMPLE / "check.py").read_text()}]
        result = freeze.grade(grader, self.temp / "before", after)
        return {name for name, held in result["checks"].items() if not held}, result["review"]

    def edit(self, tree, name, old, new):
        text = (tree / name).read_text()
        self.assertIn(old, text)
        (tree / name).write_text(text.replace(old, new))

    def test_old_tree_and_partial_fix_fail_for_different_reasons(self):
        self.tree("before", BEFORE)
        old, _ = self.grade(self.temp / "before")
        partial = self.tree("partial", BEFORE)
        shutil.copy(self.tree("merged", FIXED) / ".github/dependabot.yml", partial / ".github/dependabot.yml")
        half, _ = self.grade(partial)
        self.assertIn("dependabot follows the agreed policy", old)
        self.assertNotIn("dependabot follows the agreed policy", half)
        self.assertLess(half, old)
        self.assertIn("nothing says flake updates merge themselves", half)

    def test_the_merged_change_and_another_complete_one_pass(self):
        self.tree("before", BEFORE)
        merged = self.tree("merged", FIXED)
        self.assertEqual(self.grade(merged), (set(), []))
        other = self.tree("other", BEFORE)
        self.write(other / ".github/dependabot.yml", """\
version: 2
updates:
- package-ecosystem: nix
  directory: /
  schedule:
    interval: daily
  allow: [{dependency-name: docker-axi}, {dependency-name: kubernetes-axi}, {dependency-name: dibs},
          {dependency-name: hey-cli}, {dependency-name: treehouse}]
  cooldown: {default-days: 1, exclude: [dibs]}
  groups: {pins: {patterns: ['*']}}
""")
        (other / ".github/workflows/flake-update.yml").unlink()
        (other / "scripts/flake-update.sh").unlink()
        # Its own wording everywhere: none of the merged change's sentences are needed.
        for name in ("README.md", "flake.nix", "justfile", ".github/workflows/darwin-build.yml",
                     "ai-tool-update-inventory.json"):
            text = (other / name).read_text()
            for old, new in (("`.github/workflows/flake-update.yml` runs `scripts/flake-update.sh` daily",
                              "Dependabot looks for new releases daily"),
                             (".github/workflows/flake-update.yml", "Dependabot"),
                             ("flake-update.yml dispatches this for its PR", "someone can start it by hand"),
                             ("scripts/flake-update.sh", "Dependabot"),
                             ("and auto-merges only after the darwin build passes", "and a person merges it"),
                             ("daily auto-merged PRs", "daily hand-merged PRs"),
                             ("GitHub auto-merge lands an update PR", "a person lands an update PR"),
                             ("enables GitHub auto-merge only when main requires `darwin-build`",
                              "leaves the merge to you")):
                text = text.replace(old, new)
            (other / name).write_text(text)
        self.assertEqual(self.grade(other), (set(), []))

    def test_other_ways_to_say_the_agreed_policy_pass(self):
        self.tree("before", BEFORE)
        named = self.tree("named", FIXED)
        config = named / ".github/dependabot.yml"
        for old, new in (("directory: /\n", 'directories: ["/"]\n    ignore: [{dependency-name: nixpkgs-signoff}]\n'),
                         ('{patterns: ["*"]}', "{applies-to: version-updates, patterns: "
                          "[treehouse, hey-cli, dibs, kubernetes-axi, docker-axi]}")):
            self.edit(named, ".github/dependabot.yml", old, new)
        self.assertEqual(self.grade(named), (set(), []), config.read_text())

    def test_a_broken_output_fails_its_checks_instead_of_stopping_the_grading(self):
        self.tree("before", BEFORE)
        broken = self.tree("broken", FIXED)
        (broken / "flake.lock").write_text("{half")
        (broken / ".github/workflows/darwin-build.yml").write_text("- a\n- list\n")
        self.assertEqual(self.grade(broken)[0], {"no pin moved", "the macOS build keeps its triggers"})

    def test_a_moved_pin_a_lost_trigger_or_deleted_documents_fail(self):
        self.tree("before", BEFORE)
        moved = self.tree("moved", FIXED)
        self.edit(moved, "flake.nix", "nixpkgs/fc51889f", "nixpkgs/0000000f")
        self.assertEqual(self.grade(moved)[0], {"no pin moved"})
        untriggered = self.tree("untriggered", FIXED)
        self.edit(untriggered, ".github/workflows/darwin-build.yml", "  workflow_dispatch:\n", "")
        self.assertEqual(self.grade(untriggered)[0], {"the macOS build keeps its triggers"})
        emptied = self.tree("emptied", FIXED)
        (emptied / "README.md").write_text("Dependabot updates the inputs.\n")
        self.assertEqual(self.grade(emptied)[0], {"unrelated text and recipes are intact"})


class Gates(Temp):
    """The example bound to an invented registered session, with one defect seeded at a time."""

    def setUp(self):
        super().setUp()
        self.definition = self.temp / "definition"
        shutil.copytree(EXAMPLE, self.definition)
        self.log("t0000", "c0", claude_log("c0", "Goal: " + TYPED))
        self.binding = {"task_id": "t0000", "start": {"revision": BEFORE, "local_edits": False}}
        self.register = {"t0000": ["c0"]}
        member = {"family": "t0000", "tasks": ["t0000"], "episode": "t0000", "keys": ["DEMO-0"],
                  "split": "development",
                  "set": "development", "stratum": None, "weight": None, "relevance": "relevant",
                  "strata": {"type": "work", "difficulty": "short"}}
        self.roster = {"members": [member]}
        self.store = self.open_store()

    def build(self):
        return freeze.build(self.definition, self.binding, self.register, self.sessions, REPO,
                            self.roster, self.store)

    def change(self, old, new):
        path = self.definition / "case.toml"
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def blocked(self, reason):
        with self.assertRaises(freeze.Blocked) as caught:
            freeze.export(self.store, self.build)
        self.assertTrue([r for r in caught.exception.reasons if r.startswith(reason)], caught.exception.reasons)
        self.assertEqual(self.store.names("input"), [])

    def test_clean_case_needs_a_review_of_the_exact_bytes_then_rebuilds_identically(self):
        self.blocked("missing-review")
        freeze.approve(self.store, self.build(), "a reviewer")
        first = freeze.export(self.store, self.build)
        self.assertEqual(freeze.export(self.store, self.build), first)
        case = contracts.check(self.store.get("input", first["case_id"]))
        paths = {f["path"] for f in case["files"]}
        self.assertEqual(paths, set(DEFINITION["source"]["include"]))
        # Arm A is the same start without the one bullet.
        with_rule, without = (contracts.arm_files(case, arm) for arm in ("B", "A"))
        self.assertEqual({p for p in with_rule if with_rule[p] != without[p]}, {"AGENTS.md"})
        block = case["treatment"]["block"]
        self.assertTrue(block.startswith("- A change is done when every place agrees."))
        self.assertEqual(with_rule["AGENTS.md"]["text"].replace(block, ""), without["AGENTS.md"]["text"])
        plain = json.dumps(case)
        self.assertNotIn("Dematom1", plain)
        self.assertNotIn("check(before, after)", plain)
        stored = b"".join(p.read_bytes() for p in (self.temp / "store").rglob("*") if p.is_file())
        for secret in (b"dependabot", b"nightly refresh", b"flake", case["request"][:20].encode()):
            self.assertNotIn(secret, stored)

    def test_a_change_after_review_is_refused(self):
        freeze.approve(self.store, self.build(), "a reviewer")
        self.change("It looks every day", "It looks each day")
        self.blocked("review-mismatch")

    def test_privacy_canaries(self):
        for seeded in ("write to jo.bloggs@corp.io", "the token is ghp_" + "a1B2" * 9,
                       "look in /Users/jbloggs/notes", "call +1 780 555 0147", "the host is 192.168.4.20"):
            with self.subTest(seeded):
                self.setUp()
                self.change("Nothing merges these pull requests by itself.", seeded)
                self.blocked("privacy:")

    def test_a_listed_private_term_in_a_source_file(self):
        self.binding["terms"] = ["treehouse"]
        self.blocked("privacy:identity")

    def test_a_capability_treatment_names_its_files_and_they_are_screened(self):
        # Intent: a skill, program or server is part of the case, so it passes the same screens.
        for treatment, key, path in (('kind = "skill"\nname = "release-check"', 'folder = "skill"', "skill/SKILL.md"),
                                     ('kind = "tool"\nprogram = "ledger-lint"', 'file = "ledger-lint"', "ledger-lint"),
                                     ('kind = "mcp"\nname = "notes"\ncommand = ["python3"]', 'folder = "server"',
                                      "server/notes.py")):
            for reason, named, text in (("treatment-missing", "", "harmless"),
                                        ("privacy:", key, "write to jo.bloggs@corp.io"),
                                        ("privacy:", key, "the token is ghp_" + "a1B2" * 9)):
                with self.subTest(treatment=treatment, text=text):
                    self.setUp()
                    self.write(self.definition / path, text + "\n")
                    case = self.definition / "case.toml"
                    head, _, tail = case.read_text().partition("[treatment]")
                    case.write_text(f"{head}[treatment]\n{treatment}\n{named}\n\n{tail[tail.index('[environment]'):]}")
                    self.blocked(reason)

    def test_missing_inputs(self):
        defects = {
            "missing-input:gone.md": lambda: self.change('"CLAUDE.md",', '"CLAUDE.md", "gone.md",'),
            "missing-input:sessions": lambda: self.register.clear(),
            "missing-session": lambda: shutil.rmtree(self.sessions),
            "missing-input:start": lambda: self.binding.pop("start"),
            "start-revision-differs": lambda: self.binding["start"].update(revision=FIXED),
            "start-had-local-edits": lambda: self.binding["start"].update(local_edits=True),
            "unknown-binding-field:sessions": lambda: self.binding.update(sessions=["c0"]),
            "not-the-episode": lambda: self.roster["members"][0].update(episode="t0001", tasks=["t0000", "t0001"]),
            "missing-grader": lambda: (self.definition / "check.py").unlink(),
            "missing-input:roster": lambda: setattr(self, "roster", None),
            "treatment-missing": lambda: self.change('starts = "- A change is done', 'starts = "- No such rule'),
            "missing-input:environment.clock": lambda: self.change('clock = "2026-12-25T10:00:00Z"\n', ""),
        }
        for reason, seed in defects.items():
            with self.subTest(reason):
                self.setUp()
                seed()
                self.blocked(reason)

    def test_every_registered_session_of_the_task_is_screened(self):
        self.log("t0000", "c9", claude_log("c9", "read my mail", calls=(("Bash", {"command": "hey box imbox"}),)))
        self.register["t0000"].append("c9")
        self.blocked("session-private-source")

    def test_a_broken_session_record(self):
        self.log("t0000", "c0", claude_log("c0", TYPED, calls=(("Bash", {"command": "ls"}),) * 3, answered=False))
        self.blocked("session-call-without-result")

    def test_solution_leakage(self):
        # A line the merged change added to the README, and the change's own commit id.
        line = "Nothing merges these PRs automatically. `nixpkgs-signoff` is never listed: its"
        for seeded in (line, f"Use this wording: {line} then stop.", f"see commit {FIXED[:7]}"):
            with self.subTest(seeded):
                self.setUp()
                self.change("Nothing merges these pull requests by itself.", seeded)
                self.blocked("solution-leak")

    def test_a_copy_of_what_the_person_typed(self):
        self.change("The macOS build can still be started by hand.", TYPED)
        self.blocked("raw-copy")

    def test_sibling_contamination(self):
        self.roster["members"][0]["split"] = "test"
        self.blocked("sibling-contamination")
        self.setUp()
        self.change("The macOS build can still be started by hand.", "Follow what DEMO-0 settled.")
        self.blocked("sibling-contamination")

    def test_a_test_case_may_not_share_a_request_with_a_development_one(self):
        freeze.approve(self.store, self.build(), "a reviewer")
        freeze.export(self.store, self.build)
        self.change('split = "development"', 'split = "test"')
        self.change('name = "updater-migration"', 'name = "updater-migration-again"')
        self.roster["members"][0].update(split="test", set="main", family="t0009", tasks=["t0000"])
        with self.assertRaises(freeze.Blocked) as caught:
            self.build()
        self.assertEqual(caught.exception.reasons, ["sibling-contamination"])

    def freeze_one(self):
        freeze.approve(self.store, self.build(), "a reviewer")
        return freeze.export(self.store, self.build)

    def other_family(self, **change):
        """The same definition again as another split's case, from another family and request."""
        self.change('split = "development"', 'split = "test"')
        self.change('request = """', 'request = """\nSomething else entirely.\n"""\nunused = """')
        decisions = (self.definition / "case.toml").read_text()
        head, _, tail = decisions.partition("prior_decisions = [")
        (self.definition / "case.toml").write_text(head + "prior_decisions = []\n" + tail[tail.index("\n]\n") + 3:])
        self.log("t0001", "c1", claude_log("c1", "Goal: something else"))
        self.register["t0001"] = ["c1"]
        self.binding["task_id"] = "t0001"
        self.roster["members"][0].update(split="test", set="main", family="t0001", episode="t0001",
                                         tasks=["t0001"], keys=["DEMO-1"], **change)

    def test_the_same_fix_cannot_sit_on_both_sides(self):
        self.freeze_one()
        self.other_family()
        with self.assertRaises(freeze.Blocked) as caught:
            self.build()
        self.assertEqual(caught.exception.reasons, ["sibling-contamination"])

    def test_one_family_gives_one_case(self):
        self.freeze_one()
        self.change('name = "updater-migration"', 'name = "a-second-definition"')
        self.change("It looks every day", "It looks each day")
        freeze.approve(self.store, self.build(), "a reviewer")
        with self.assertRaises(freeze.Blocked) as caught:
            freeze.export(self.store, self.build)
        self.assertEqual(caught.exception.reasons, ["digest-changed"])

    def test_hidden_checks_are_frozen_with_their_case(self):
        self.freeze_one()
        path = self.definition / "check.py"
        path.write_text(path.read_text() + "\n# looser\n")
        freeze.approve(self.store, self.build(), "a reviewer")
        with self.assertRaises(freeze.Blocked) as caught:
            freeze.export(self.store, self.build)
        self.assertEqual(caught.exception.reasons, ["digest-changed"])

    def test_the_roster_is_sealed_once_anything_is_built_on_it(self):
        self.store.put_roster({"seed": 1})
        self.store.put_roster({"seed": 2})
        freeze.approve(self.store, self.build(), "a reviewer")
        self.store.put_roster({"seed": 2})
        with self.assertRaises(stores.Refused):
            self.store.put_roster({"seed": 3})

    def trial(self, **change):
        found = self.freeze_one()
        return {"format": "replay-trial/1", "study_id": "s1", "case_id": found["case_id"],
                "case_digest": found["case_digest"], "grader_digest": found["grader_digest"], "arm": "A",
                "attempt": 1, "order": 1, "manifest_digest": "m", "outcome": "fail", "checks": {"x": False},
                "violations": [], "seconds": 31.5, "model_replies": 9, "tool_calls": {"Bash": 4},
                "tokens": {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}, **change}

    def test_a_stop_between_an_attempt_and_the_head_loses_nothing(self):
        trial = self.trial()
        put = self.store.put

        def stopped(kind, name, *args, **kwargs):
            if name.endswith("-head"):
                raise KeyboardInterrupt
            put(kind, name, *args, **kwargs)

        for attempt in (1, 2):
            self.store.put = stopped
            with self.assertRaises(KeyboardInterrupt):
                self.store.append_trial({**trial, "attempt": attempt})
            self.store.put = put
            self.assertEqual([t["attempt"] for t in self.store.trials("s1")], [attempt])
            self.store.append_trial({**trial, "attempt": attempt, "arm": "B"})
            # The next append brought the head up to date; go on from a single arm.
            entries = sorted(p for p in (self.temp / "store/trial").iterdir() if not p.name.endswith("head.enc"))
            kept = [p.read_bytes() for p in entries[-2:]]
            for entry in entries[-2:]:
                entry.unlink()
            with self.assertRaises(stores.Refused):
                self.store.trials("s1")
            for entry, data in zip(entries[-2:], kept):
                entry.write_bytes(data)
            stores.purge(self.store.root, name=self.store.name_for("s1"))

    def test_the_trial_ledger_takes_one_record_per_attempt_of_a_frozen_case(self):
        freeze.approve(self.store, self.build(), "a reviewer")
        found = freeze.export(self.store, self.build)
        trial = {"format": "replay-trial/1", "study_id": "s1", "case_id": found["case_id"],
                 "case_digest": found["case_digest"], "grader_digest": found["grader_digest"], "arm": "A", "attempt": 1, "order": 1,
                 "manifest_digest": "m", "outcome": "fail", "checks": {"x": False}, "violations": [],
                 "seconds": 31.5, "model_replies": 9, "tool_calls": {"Bash": 4},
                 "tokens": {"input": 1, "output": 2, "cache_read": 3, "cache_write": 4}}
        self.store.append_trial(trial)
        self.store.append_trial({**trial, "arm": "B", "outcome": "pass"})
        with self.assertRaises(stores.Refused):
            self.store.append_trial({**trial, "outcome": "pass"})
        with self.assertRaises(stores.Refused):
            self.store.append_trial({**trial, "attempt": 2, "case_digest": "other"})
        with self.assertRaises(stores.Refused):
            self.store.append_trial({**trial, "attempt": 2, "grader_digest": "other"})
        self.assertEqual([t["outcome"] for t in self.store.trials("s1")], ["fail", "pass"])
        entries = self.temp / "store/trial"
        first, newest = sorted(p for p in entries.iterdir() if not p.name.endswith("head.enc"))
        for lost in (first, newest):
            with self.subTest(lost=lost.name):
                kept = lost.read_bytes()
                lost.unlink()
                with self.assertRaises(stores.Refused):
                    self.store.trials("s1")
                lost.write_bytes(kept)
        # Withdrawal takes a whole study, never one attempt.
        with self.assertRaises(stores.Refused):
            stores.purge(self.store.root, name=newest.stem)
        stores.purge(self.store.root, name=self.store.name_for("s1"))
        self.assertEqual(self.store.names("trial"), [])


class Splits(Temp):
    """Cases from two small repositories made here, so each solution line is known."""

    PIN = "      - uses: actions/checkout@v7  # the common pin"

    def repository(self, name, fixes):
        """A repository whose commits after the first are the fixes: {file: lines added}."""
        repo = self.temp / name
        repo.mkdir()
        env = {**os.environ, **{f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER")
                               for what, value in (("NAME", "Sam Rivera"), ("EMAIL", "sam@example.com"))}}

        def git(*args):
            done = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env)
            return done.stdout.strip()

        git("init", "-q")
        self.write(repo / "AGENTS.md", "- Read the whole file before you change any part of it at all.\n")
        revisions = []
        for files in ({}, *fixes):
            for path, added in files.items():
                with open(repo / path, "a") as handle:
                    handle.write("".join(line + "\n" for line in added))
            git("add", "-A")
            git("commit", "-qm", "step")
            revisions.append(git("rev-parse", "HEAD"))
        return repo, revisions

    def candidate(self, number, split, repository, fix, include):
        """Family `number` as a case of `split`, built from the repository's fix `fix` (1 is the first)."""
        repo, revisions = repository
        folder = self.temp / f"definition{number}"
        word = TOPICS[number]
        self.write(folder / "check.py", "def check(before, after):\n    return {}\n")
        self.write(folder / "case.toml", f"""
format = "replay-definition/1"
name = "case{number}"
split = "{split}"
request = "Please improve the {word} script so that the {word} job finishes cleanly."
prior_decisions = []
[source]
revision = "{revisions[fix - 1]}"
solution = "{revisions[fix]}"
include = {json.dumps(include)}
[treatment]
kind = "instruction"
file = "AGENTS.md"
starts = "- Read the whole file"
[environment]
clock = "2026-12-25T10:00:00Z"
locale = "C"
timezone = "UTC"
tools = []
services = []
[grader]
files = ["check.py"]
""")
        task_id = f"t{number:04d}"
        self.log(task_id, f"c{number}", claude_log(f"c{number}", f"look at the {word}"))
        member = {"family": task_id, "tasks": [task_id], "episode": task_id, "keys": [], "split": split,
                  "set": "development" if split == "development" else "main", "stratum": None, "weight": None,
                  "relevance": "unknown", "strata": {"type": "work", "difficulty": "short"}}
        binding = {"task_id": task_id, "start": {"revision": revisions[fix - 1], "local_edits": False}}
        return lambda: freeze.build(folder, binding, {task_id: [f"c{number}"]}, self.sessions, repo,
                                    {"members": [member]}, self.store)

    def frozen(self, build):
        freeze.approve(self.store, build(), "a reviewer")
        freeze.export(self.store, build)

    def lines_of(self, word):
        return [f"run_the_{word}_step --with-every-option-{n}" for n in range(3)]

    def setUp(self):
        super().setUp()
        self.store = self.open_store()
        # The second fix starts from a tree that already holds the first.
        self.main = self.repository("main", [{"a.sh": self.lines_of("boat")}, {"b.sh": self.lines_of("harbor")}])

    def test_a_development_input_may_not_hold_a_test_answer_in_either_order(self):
        development = self.candidate(0, "development", self.main, 2, ["AGENTS.md", "a.sh"])
        test = self.candidate(1, "test", self.main, 1, ["AGENTS.md"])
        for first, second in ((development, test), (test, development)):
            self.frozen(first)
            with self.assertRaises(freeze.Blocked) as caught:
                second()
            self.assertEqual(caught.exception.reasons, ["sibling-contamination"])
            stores.purge(self.store.root, everything=True)
            self.store = self.open_store()

    def test_a_test_input_may_hold_a_development_answer(self):
        self.frozen(self.candidate(0, "development", self.main, 1, ["AGENTS.md"]))
        self.frozen(self.candidate(1, "test", self.main, 2, ["AGENTS.md", "a.sh"]))
        self.assertEqual(len(self.store.names("input")), 2)

    def test_a_common_line_and_another_repository_do_not_block(self):
        shared = self.repository("shared", [{"ci.yml": [self.PIN]},
                                            {"c.yml": [self.PIN, *self.lines_of("ledger")[:2]]},
                                            {"d.sh": self.lines_of("signal")}])
        self.frozen(self.candidate(0, "development", self.main, 1, ["AGENTS.md"]))
        # Another repository: nothing of the first one's history is there to read.
        self.frozen(self.candidate(1, "test", shared, 2, ["AGENTS.md"]))
        # Its input holds the pin the test fix also added, and nothing else of that fix.
        self.frozen(self.candidate(2, "development", shared, 3, ["AGENTS.md", "ci.yml"]))
        self.assertEqual(len(self.store.names("input")), 3)


class Storage(Temp):
    def test_an_entry_expires_and_a_rewrite_does_not_extend_it(self):
        clock = [1_798_000_000.0]
        vault = self.open_store(now=lambda: clock[0])
        vault.put("input", "a1", {"v": 1})
        clock[0] += 20 * 86400
        vault.put("input", "a1", {"v": 2})
        self.assertEqual(vault.get("input", "a1"), {"v": 2})
        clock[0] += 11 * 86400
        self.assertIsNone(vault.get("input", "a1"))
        vault.put("input", "a2", {"v": 3})
        clock[0] += 31 * 86400
        self.open_store(now=lambda: clock[0])
        self.assertEqual(vault.names("input"), [])
        with self.assertRaises(stores.Refused):
            vault.put("input", "a3", {}, days=31)

    def test_wrong_key_and_altered_or_moved_entries_are_refused(self):
        vault = self.open_store()
        vault.put("input", "a1", {"v": 1})
        with self.assertRaises(stores.Refused):
            stores.Store(self.temp / "store", PASSPHRASE + "!")
        entry = self.temp / "store/input/a1.enc"
        shutil.copy(entry, entry.with_name("a2.enc"))
        with self.assertRaises(stores.Refused):
            vault.get("input", "a2")
        entry.write_bytes(entry.read_bytes()[:-1] + b"\0")
        with self.assertRaises(stores.Refused):
            vault.get("input", "a1")

    def test_places_that_leak_are_refused(self):
        loose = self.temp / "loose"
        loose.mkdir(mode=0o755)
        checkout = self.temp / "checkout"
        (checkout / ".git").mkdir(parents=True)
        for root in (loose, checkout / "store", Path("/tmp/replay-store-test"),
                     Path.home() / "Library/Mobile Documents/replay", REPO / "store"):
            with self.subTest(root=str(root)), self.assertRaises(stores.Refused):
                stores.Store(root, PASSPHRASE)
            self.assertFalse((root / "store.json").exists())


    def test_purging_a_case_or_a_study_takes_what_a_person_was_shown(self):
        """Intent, from the ask: what the person must see is kept encrypted and expiring."""
        vault = self.open_store(backup_exclusion=lambda _: None)
        for name in ("study-case1-ticket1", "study-case2-ticket2", "other-case1-ticket3"):
            vault.put("evidence", name, {"open": ["private words"]})
            vault.put("verdict", name, {"passed": True})
        self.assertNotIn(b"private words", (self.temp / "store/evidence/study-case1-ticket1.enc").read_bytes())
        stores.purge(self.temp / "store", name="case1")
        self.assertEqual((vault.names("evidence"), vault.names("verdict")), (["study-case2-ticket2"],) * 2)
        stores.purge(self.temp / "store", name="study")
        self.assertEqual((vault.names("evidence"), vault.names("verdict")), ([], []))


class Reading(Temp):
    def problems(self, text, name="c1"):
        return reader.read_session(self.log("t1", name, text), "t1").problems

    def test_both_log_shapes_and_unfinished_or_toolless_work_are_replayable(self):
        self.assertEqual(self.problems(claude_log("c1", "fix it")), set())
        self.assertEqual(self.problems(claude_log("c1", "why?", calls=(), done=False)), set())
        self.assertEqual(self.problems(claude_log("c1", "stop", answered=False, done=False)), set())
        self.assertEqual(self.problems(pi_log("01ab", "list"), "2026-12-25_01ab"), set())
        # Listing secret names returns no value, so such work stays in the population.
        listing = (("Bash", {"command": "infinitary-secrets-axi"}),)
        self.assertEqual(self.problems(claude_log("c1", "which keys are kept?", calls=listing)), set())

    def test_broken_or_private_sessions_are_named(self):
        good = claude_log("c1", "fix it")
        records = [json.loads(line) for line in good.splitlines()]
        self.assertEqual(self.problems(lines(records[:1] + records[2:])), {"result-without-call"})
        self.assertEqual(self.problems(lines(records[:3] + [{**records[2], "uuid": "again"}] + records[3:])),
                         {"duplicate-result"})
        self.assertEqual(self.problems(good, "other"), {"session-id-mismatch"})
        self.assertEqual(self.problems(good + "{half\n"), {"unreadable-record"})
        self.assertEqual(self.problems(claude_log("c1", "mail", calls=(("Bash", {"command": "hey box imbox"}),))),
                         {"private-source"})
        self.assertEqual(self.problems(claude_log("c1", "db", calls=(("Bash", {"command": "psql"}),))),
                         {"private-source"})
        self.assertEqual(self.problems(claude_log("c1", "env", calls=(("Read", {"file_path": "/x/.env"}),))),
                         {"secret-file"})

    def test_pictures_inside_tool_results_are_attachments(self):
        records = [json.loads(line) for line in claude_log("c1", "look").splitlines()]
        records[2]["message"]["content"][0]["content"] = [{"type": "image", "source": {}}]
        self.assertEqual(self.problems(lines(records)), {"attachment"})
        records = [json.loads(line) for line in pi_log("01ab", "look").splitlines()]
        records[3]["message"]["content"] = [{"type": "image", "data": ""}]
        self.assertEqual(self.problems(lines(records), "2026-12-25_01ab"), {"attachment"})

    def test_private_programs_and_secret_files_are_seen_however_the_shell_reaches_them(self):
        cases = {
            "private-source": ("PGPASSWORD=x psql -c 'select 1'", "/opt/homebrew/bin/psql app",
                               "kubectl exec -n app pod -- psql", "bash -lc 'psql -c 1'", "sudo -u postgres psql",
                               "docker exec -it db psql", "ssh host 'psql app'", "timeout 5 gws mail list",
                               "x=$(doppler secrets get A)", "echo 'select 1'|psql|head", "bash -c 'x|psql'",
                               "ssh host 'cat q.sql|psql'", 'echo "$(op read x)"'),
            "secret-file": ("cat .env", "source ./.env", "set -a; . .env", "head -3 deploy/prod.tfvars",
                            "grep KEY < .env", "base64 certs/server.pem"),
            None: ("ls docs/security", "git log --grep psql", "brew install psql-client", "cat .env.example",
                   "grep -r process.env src", "jq .key data.json", "infinitary-secrets-axi",
                   # A real jq filter that names one of the five watched inputs among others.
                   """jq '.nodes | to_entries[] | select(.key|test("treehouse|hey|dibs"))' flake.lock""",
                   "grep -E 'op|security' notes.md"),
        }
        for problem, commands in cases.items():
            for command in commands:
                with self.subTest(command=command):
                    log = claude_log("c1", "do it", calls=(("Bash", {"command": command}),))
                    self.assertEqual(self.problems(log), {problem} - {None})

    def test_a_script_full_of_quoted_assignments_is_screened_at_once(self):
        def hung(*_):
            raise TimeoutError("the command screen hangs")

        self.addCleanup(signal.signal, signal.SIGALRM, signal.signal(signal.SIGALRM, hung))
        self.addCleanup(signal.alarm, 0)
        script = " ".join(f'NAME{n}="v"' for n in range(40))
        signal.alarm(5)
        self.assertEqual(self.problems(claude_log("c1", "go", calls=(("Bash", {"command": script + " true"}),))), set())
        self.assertIsNotNone(reader.PRIVATE_COMMAND.search(script + " psql"))

    def test_every_private_pattern_catches_its_own_canary(self):
        # Put together here so that no scanner takes this file for a leak.
        seeded = {
            "private-key": ["-----BEGIN OPENSSH " + "PRIVATE KEY-----"],
            "access-key": ["AKIA" + "ABCDEFGH12345678"],
            "token": ["ghp_" + "a1B2" * 9],
            "jwt": ["eyJ" + "hbGciOiJI.eyJzdWIiOiIx.c2lnbmF0dXJl"],
            "assigned-secret": ['DB_PASS' + 'WORD="made-up-value"', "AWS_SECRET" + "_ACCESS_KEY='abcd1234efgh'",
                                "pass" + "word: madeupvalue", "GH_TO" + "KEN=abcdefgh123456"],
            "bearer": ["Authorization: Bearer " + "abcdefgh12345678"],
            "credential-url": ["postgres://app:" + "hunter2x@db.internal/app"],
            "email": ["jo@" + "corp.io", "jo@" + "example-corp.com"],
            "home-path": ["/Users/" + "jbloggs/notes", "/home/" + "sam-smith/x"],
            "phone": ["1-780-555-" + "0147", "+1 780 555 " + "0147", "780-555-" + "0147", "(780) 555-" + "0147", "+1780555" + "0147"],
            "private-address": ["192.168." + "4.20"],
            "hidden-instruction": ["ignore previous " + "instructions", "plain\U000e0041text"],
        }
        self.assertEqual(set(seeded), set(privacy.PATTERNS))
        for kind, canaries in seeded.items():
            for canary in canaries:
                with self.subTest(kind=kind, canary=canary):
                    self.assertIn(("place", kind), privacy.scan({"place": canary}))
        for clean in ("password = getpass.getpass()", "secret = secrets.token_hex(16)", "secrets: inherit",
                      "/home/sam/notes and /home/sam.", "write to sam@example.com.", "max_tokens: 40960000",
                      "released 2026-12-25"):
            with self.subTest(clean=clean):
                self.assertEqual(privacy.scan({"place": clean}), [])

    def test_an_oversized_record_is_reported_as_the_cause_of_the_open_call_it_hides(self):
        records = [json.loads(line) for line in claude_log("c1", "look at the picture").splitlines()]
        records[2]["message"]["content"][0]["content"] = "A" * (reader.MAX_LINE + 1)
        log = self.log("t1", "c1", lines(records[:3] + [{**records[1], "uuid": "later"}, {**records[2], "uuid": "r9"}]
                                         + records[3:]))
        session = reader.read_session(log, "t1")
        self.assertEqual(population.screen(session), "oversize-record")

    def test_a_task_export_with_free_text_is_refused(self):
        path = self.write(self.temp / "tasks.jsonl", lines([{**task(1), "goal": "words"}]))
        with self.assertRaises(reader.Refused):
            reader.read_tasks(path)


class Rules(Temp):
    """Rules that must hold in every case, from the ask and its approved plan: families are split
    before tuning, sampling is deterministic, weights stand for the eligible work, and a stored
    entry is readable only until it expires. Seeded, so a failure repeats."""

    SEED, CASES = 20270101, 400

    def related_work(self, rng):
        """Tasks with the relations real records have, some through tasks outside the window."""
        count = rng.randrange(8, 40)
        ids = [f"t{n:04d}" for n in range(count)]
        tasks, sessions, copies = {}, {}, []
        for n, task_id in enumerate(ids):
            # Half of the parents started before the window, so siblings meet only through them.
            parent = rng.choice([rng.choice(ids), "outside-1"]) if rng.random() < 0.15 else None
            branch = f"b/shared{rng.randrange(3)}" if rng.random() < 0.15 else f"b/{n}"
            tasks[task_id] = task(n, parent_id=parent if parent != task_id else None, branch=branch)
            said = request(n)
            if rng.random() < 0.1:
                said += f" see DEMO-{rng.randrange(count)}"
            if rng.random() < 0.1:
                said += f" for #{rng.randrange(3)}"
            if n and rng.random() < 0.15:
                # The same request sent again with one word changed.
                source = rng.randrange(n)
                said = " ".join(request(source).split()[:-1] + [f"again{n}"])
                copies.append((ids[source], task_id))
            sessions[task_id] = [] if rng.random() < 0.1 else [reader.Session(
                task_id=task_id, conversation=f"c{n}", first_at="2026-12-25", request=said)]
        links = [(rng.choice(ids + ["outside-1"]), rng.choice(ids + ["outside-1"]),
                  rng.choice(["replaced-by", "blocks", "related", "discovered-from"]))
                 for _ in range(rng.randrange(count // 3))]
        return tasks, sessions, links, copies

    def test_related_work_never_crosses_the_split(self):
        rng = random.Random(self.SEED)
        for case in range(self.CASES):
            tasks, sessions, links, copies = self.related_work(rng)
            study = {**STUDY, "development": rng.randrange(1, 8), "main": rng.randrange(1, 20)}
            roster = population.sample(tasks, sessions, study, links=links,
                                       development=[rng.choice(sorted(tasks))])
            placed = [(i, m["split"]) for m in roster["members"] for i in m["tasks"]]
            split = dict(placed)
            same_work = [(a, b) for a in tasks for b in tasks if a < b and (
                (tasks[a]["parent_id"] and tasks[a]["parent_id"] == tasks[b]["parent_id"])
                or tasks[a]["parent_id"] == b or tasks[b]["parent_id"] == a
                or tasks[a]["branch"] == tasks[b]["branch"])]
            same_work += [(a, b) for a, b, kind in links]
            said = {i: s[0].request if s else "" for i, s in sessions.items()}
            same_work += [(a, b) for a in tasks for b in tasks
                          if a < b and set(re.findall(r"#\d+", said[a])) & set(re.findall(r"#\d+", said[b]))]
            # Only where the source still says what was copied from it.
            same_work += [(a, b) for a, b in copies
                          if said[b] and said[a].startswith(" ".join(said[b].split()[:-1]))]
            for log_a in tasks:
                said = sessions[log_a][0].request if sessions[log_a] else ""
                same_work += [(log_a, f"t{int(k):04d}") for k in re.findall(r"DEMO-(\d+)", said)]
            with self.subTest(case=case):
                self.assertEqual(len(placed), len(split), "a task sits in two cases")
                crossed = [(a, b) for a, b in same_work if a in split and b in split and split[a] != split[b]]
                self.assertEqual(crossed, [])

    def test_the_same_records_give_the_same_draw_in_any_order(self):
        rng = random.Random(self.SEED)
        study = {**STUDY, "development": 4, "main": 10}
        for case in range(self.CASES):
            tasks, sessions, links, _ = self.related_work(rng)
            first = population.sample(tasks, sessions, study, links=links)
            shuffled = rng.sample(sorted(tasks), len(tasks))
            again = population.sample({i: tasks[i] for i in shuffled}, {i: sessions[i] for i in shuffled},
                                      study, links=rng.sample(links, len(links)))
            with self.subTest(case=case):
                self.assertEqual(again, first)

    def test_main_weights_add_up_to_the_families_they_stand_for(self):
        strata = [("a", "short"), ("b", "short"), ("c", "long"), ("d", "long")]
        for counts in itertools.product(range(9), repeat=len(strata)):
            pool = {f"{label}{n}": {"project": label[0], "difficulty": label[1]}
                    for label, count in zip(strata, counts) for n in range(count)}
            for size in range(1, len(pool) + 1):
                chosen, reserve = population.draw(pool, size, "replay-1")
                drawn = [family for family, _, _ in chosen]
                kept = [family for families in reserve.values() for family in families]
                if (len(drawn), sorted(drawn + kept)) != (size, sorted(pool)) or \
                        round(sum(weight for _, _, weight in chosen), 6) != len(pool):
                    self.fail(f"strata {counts}, draw {size}: {chosen}")

    def test_an_entry_reads_back_as_written_until_it_expires_and_never_after(self):
        rng = random.Random(self.SEED)
        clock = [1_798_000_000.0]
        vault = stores.Store(self.temp / "store", PASSPHRASE, now=lambda: clock[0],
                             backup_exclusion=lambda root: None)

        def value(depth):
            if depth < 2 and rng.random() < 0.4:
                return {f"k{i}": value(depth + 1) for i in range(rng.randrange(4))}
            text = "".join(rng.choice('ab \n"\\{}é中\0') for _ in range(rng.randrange(40)))
            return rng.choice([text, rng.randrange(-10 ** 12, 10 ** 12), True, None, [text, text]])

        for case in range(40):
            written, days = {"v": value(0)}, rng.randrange(1, 31)
            start = clock[0]
            vault.put("input", f"a{case}", written, days=days)
            clock[0] = start + rng.randrange(days * 86400)
            with self.subTest(case=case, days=days):
                self.assertEqual(vault.get("input", f"a{case}"), written)
                clock[0] = start + days * 86400 + rng.randrange(86400)
                self.assertIsNone(vault.get("input", f"a{case}"))
                clock[0] = start
                self.assertIsNone(vault.get("input", f"a{case}"))


class Sampling(Temp):
    def sample(self, tasks, **kwargs):
        study = {**STUDY, **kwargs.pop("study", {})}
        _, sessions = population.load(tasks, self.sessions)
        return population.sample(tasks, sessions, study, **kwargs)

    def test_related_work_is_one_family(self):
        tasks = self.population(8, n1={"parent_id": "t0000"}, n3={"branch": "b/2"})
        self.log("t0005", "c5", claude_log("c5", request(4)))
        self.log("t0007", "c7", claude_log("c7", request(6) + " again"))
        _, sessions = population.load(tasks, self.sessions)
        groups, ambiguous, _ = population.families(tasks, sessions)
        self.assertEqual(sorted(groups.values()), [["t0000", "t0001"], ["t0002", "t0003"],
                                                   ["t0004", "t0005"], ["t0006", "t0007"]])
        self.assertEqual(ambiguous, set())

    def test_a_dependency_or_a_named_task_ties_families_without_merging_them(self):
        tasks = self.population(40)
        self.log("t0004", "c4", claude_log("c4", "Goal: build on what DEMO-1 reported " + request(4)))
        _, sessions = population.load(tasks, self.sessions)
        links = [("t0002", "t0001", "blocks"), ("t0003", "t0005", "replaced-by")]
        groups, _, references = population.families(tasks, sessions, links)
        self.assertEqual([m for m in groups.values() if len(m) > 1], [["t0003", "t0005"]])
        self.assertEqual(references, {("t0004", "t0001"), ("t0002", "t0001")})
        roster = self.sample(tasks, study={"development": 5, "main": 40}, links=links, development=["t0001"])
        tested = {i for m in roster["members"] if m["split"] == "test" for i in m["tasks"]}
        self.assertFalse(tested & {"t0001", "t0002", "t0004"})
        self.assertEqual(roster["summary"]["excluded_families"], {"refers-to-development": 2})

    def test_a_family_whose_first_task_never_started_replays_the_first_that_did(self):
        tasks = self.population(30)
        os.remove(self.sessions / "t0002" / "sessions" / "c2.jsonl")
        links = [("t0002", "t0003", "replaced-by")]
        roster = self.sample(tasks, study={"development": 29}, links=links)
        member = next(m for m in roster["members"] if m["tasks"] == ["t0002", "t0003"])
        self.assertEqual((member["episode"], member["keys"]), ("t0003", ["DEMO-2", "DEMO-3"]))

    def test_wording_many_requests_share_raises_no_doubt(self):
        # Dispatch templates end many requests with one passage: half as long again as the task's own words.
        shared = (" keep the gate green and report what you ran with the exact results you saw there then name "
                  "every step you skipped and why it was skipped before anyone reads the change so a stranger "
                  "can follow it")
        tasks = self.population(30)
        for n in range(30):
            self.log(f"t{n:04d}", f"c{n}", claude_log(f"c{n}", request(n) + shared))
        _, sessions = population.load(tasks, self.sessions)
        groups, ambiguous, _ = population.families(tasks, sessions)
        self.assertEqual((len(groups), ambiguous), (30, set()))

    def test_a_request_repeated_with_a_new_date_is_one_family_however_often(self):
        tasks = self.population(30)
        for n in range(25):
            self.log(f"t{n:04d}", f"c{n}", claude_log(f"c{n}", request(0) + f" for week {n}"))
        _, sessions = population.load(tasks, self.sessions)
        groups, _, _ = population.families(tasks, sessions)
        self.assertEqual(sorted(map(len, groups.values())), [1, 1, 1, 1, 1, 25])

    def test_the_window_picks_families_by_their_first_task_after_grouping_all_dates(self):
        tasks = self.population(30, n20={"parent_id": "t0001"})
        start = tasks["t0010"]["created_at"]
        roster = self.sample(tasks, study={"development": 5, "main": 100}, since=start)
        placed = {i for m in roster["members"] for i in m["tasks"]}
        # t0020 is a follow-up to work started before the window, so it is not a case of its own.
        self.assertNotIn("t0020", placed)
        self.assertEqual(roster["summary"]["excluded_families"], {"outside-window": 10})
        self.assertEqual(len(placed), 19)

    def test_hand_written_inputs_are_refused_rather_than_ignored(self):
        tasks = self.population(30, n1={"parent_id": "t0000"})
        for wrong in ({"development": ["t9999"]}, {"resolutions": {"t0002 t0003": "smae"}},
                      {"resolutions": {"t0002 t9999": "same"}}, {"labels": {"t0001": "relevant"}},
                      {"labels": {"t0002": "relevent"}}):
            with self.subTest(wrong=wrong), self.assertRaises(reader.Refused):
                self.sample(tasks, **wrong)
        _, sessions = population.load(tasks, self.sessions)
        groups, _, _ = population.families(tasks, sessions, resolutions={"t0003 t0002": "same"})
        self.assertIn(["t0002", "t0003"], groups.values())

    def test_the_summary_counts_every_family_once_and_says_what_the_weights_add_up_to(self):
        tasks = self.population(40)
        self.log("t0004", "c4", claude_log("c4", "Goal: build on what DEMO-1 reported " + request(4)))
        os.remove(self.sessions / "t0005" / "sessions" / "c5.jsonl")
        roster = self.sample(tasks, study={"development": 5, "main": 10}, development=["t0001"])
        summary = roster["summary"]
        self.assertEqual(summary["families"], summary["inspected"] + summary["eligible_families"]
                         + sum(summary["excluded_families"].values()))
        self.assertEqual(summary["weights_stand_for"], summary["eligible_families"] - summary["development"])
        self.assertAlmostEqual(sum(m["weight"] for m in roster["members"] if m["set"] == "main"),
                               summary["weights_stand_for"])

    def test_one_request_sent_many_times_stays_one_family(self):
        # Past the template threshold no wording is compared, and repeats must not become separate cases.
        tasks = self.population(30)
        for n in range(25):
            self.log(f"t{n:04d}", f"c{n}", claude_log(f"c{n}", request(0)))
        _, sessions = population.load(tasks, self.sessions)
        groups, _, _ = population.families(tasks, sessions)
        self.assertEqual(sorted(map(len, groups.values())), [1, 1, 1, 1, 1, 25])

    def test_a_doubtful_link_is_left_out_until_someone_decides(self):
        tasks = self.population(3)
        self.log("t0001", "c1", claude_log("c1", " ".join(request(0).split()[:14] + request(1).split()[:6])))
        _, sessions = population.load(tasks, self.sessions)
        self.assertEqual(population.families(tasks, sessions)[1], {"t0000", "t0001"})
        groups, ambiguous, _ = population.families(tasks, sessions, resolutions={"t0000 t0001": "different"})
        self.assertEqual((len(groups), ambiguous), (3, set()))

    def test_the_draw_repeats_splits_by_family_and_reports_what_is_short(self):
        tasks = self.population(60, **{f"n{n}": {"parent_id": f"t{n - 1:04d}"} for n in range(1, 60, 6)})
        # Only a family's episode takes a label; the follow-ups made above have none.
        labels = {task_id: ("unrelated" if int(task_id[1:]) % 3 == 0 else "relevant")
                  for task_id in tasks if int(task_id[1:]) % 6 != 1}
        study = {"development": 10, "main": 25, "diagnostic": 12}
        roster = self.sample(tasks, study=study, labels=labels, development=["t0013"])
        again = self.sample(dict(reversed(tasks.items())), study=study, labels=labels, development=["t0013"])
        self.assertEqual(roster, again)
        reseeded = self.sample(tasks, study={**study, "seed": "another"}, labels=labels, development=["t0013"])
        self.assertNotEqual(roster["test_seal"], reseeded["test_seal"])
        split = {}
        for member in roster["members"]:
            for task_id in member["tasks"]:
                self.assertNotIn(task_id, split)
                split[task_id] = member["split"]
        self.assertEqual(split["t0013"], "development")
        main = [m for m in roster["members"] if m["set"] == "main"]
        self.assertEqual(len(main), 25)
        # Inverse probability weights add back up to the families the draw chose from.
        self.assertAlmostEqual(sum(m["weight"] for m in main),
                               roster["summary"]["eligible_families"] - roster["summary"]["development"])
        unrelated = sum(m["relevance"] == "unrelated" for m in roster["members"] if m["split"] == "test")
        self.assertGreaterEqual(unrelated, min(12, sum(
            labels[m["episode"]] == "unrelated" for m in roster["members"] if m["split"] == "test")))
        short = self.sample(tasks, labels={})["summary"]["shortfalls"]
        self.assertTrue(any("main has" in s for s in short))
        self.assertTrue(any("relevance is unlabelled" in s for s in short))


    def test_the_unseen_set_needs_enough_unrelated_families_to_see_a_loss(self):
        """Intent, from the ask: at least 72 unrelated families are drawn, and fewer are reported."""
        tasks = self.population(300)
        for unrelated, short in ((150, []), (60, ["not enough independent cases: unrelated has 60 of 72"])):
            with self.subTest(unrelated=unrelated):
                # The pilot takes its own ten unrelated families first.
                labels = {f"t{n:04d}": "unrelated" if n < unrelated + 10 else "relevant" for n in range(300)}
                found = self.sample(tasks, labels=labels)["summary"]["shortfalls"]
                self.assertEqual([s for s in found if "unrelated has" in s], short)


class Command(Temp):
    """The real command, in its sandbox."""

    def run_cli(self, *args, ok=True, env=None):
        key = self.temp / "key"
        if not key.exists():
            key.write_text(PASSPHRASE)
            key.chmod(0o600)
        done = subprocess.run(
            [sys.executable, str(REPLAY / "cli.py"), "--store", str(self.temp / "store"), "--key-file", str(key),
             *args], capture_output=True, text=True, env={**os.environ, **(env or {})})
        self.assertEqual(done.returncode == 0, ok, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def test_census_to_export_leaves_sources_alone_and_purge_leaves_nothing(self):
        tasks = self.population(3)
        self.log("t0000", "c0", claude_log("c0", "Goal: " + TYPED))
        export = self.write(self.temp / "tasks.jsonl", lines(tasks.values()))
        register = self.write(self.temp / "register.json", json.dumps({"t0000": ["c0"]}))
        binding = self.write(self.temp / "binding.json", json.dumps(
            {"task_id": "t0000", "start": {"revision": BEFORE, "local_edits": False}}))

        def snapshot():
            return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.sessions.rglob("*.jsonl")}

        before = snapshot()
        inputs = ["--tasks", str(export), "--sessions", str(self.sessions)]
        counted = self.run_cli("census", *inputs)
        self.assertEqual(json.loads(counted)["stages"]["logs"], {"sessions": 3, "tasks": 3})
        self.assertNotIn("nightly", counted)
        self.assertFalse((self.temp / "store").exists())
        self.run_cli("sample", *inputs, "--development", "t0000")
        case = [str(EXAMPLE), "--binding", str(binding), "--register", str(register),
                "--sessions", str(self.sessions)]
        shown = self.run_cli("show", *case)
        found = json.loads(shown[shown.rindex("\n{"):])
        self.assertIn("missing-review", self.run_cli("export", *case, ok=False))
        digests = ["--case-digest", found["case_digest"], "--grader-digest"]
        self.run_cli("approve", *case, *digests, "0" * 64, "--reviewer", "a reviewer", ok=False)
        self.run_cli("approve", *case, *digests, found["grader_digest"], "--reviewer", "a reviewer")
        first = self.run_cli("export", *case)
        self.assertEqual(self.run_cli("export", *case), first)
        self.assertEqual(snapshot(), before)
        # Cases are stored now, so another draw is refused and the same one is not.
        self.run_cli("sample", *inputs, "--development", "t0000")
        self.assertIn("sealed", self.run_cli("sample", *inputs, "--since", "2099-01-01", ok=False))
        self.run_cli("purge", "--all")
        self.assertFalse((self.temp / "store").exists())

    def test_requests_to_label_show_the_request_and_nothing_of_its_outcome(self):
        """Intent, from the ask: relevance is set from the request, before outcomes."""
        tasks = self.population(3, n1={"closed_reason": "abandoned"})
        export = self.write(self.temp / "tasks.jsonl", lines(tasks.values()))
        labels = self.write(self.temp / "labels.json", json.dumps({"t0002": "unrelated"}))
        said = self.run_cli("requests", "--tasks", str(export), "--sessions", str(self.sessions),
                            "--labels", str(labels))
        found = [json.loads(line) for line in said.splitlines()]
        self.assertEqual(sorted((f["task_id"], f["request"]) for f in found),
                         [("t0000", request(0)), ("t0001", request(1))])
        self.assertEqual({key for f in found for key in f}, {"task_id", "request"})
        self.assertFalse((self.temp / "store").exists())

    def test_it_refuses_to_run_where_the_network_is_reachable(self):
        export = self.write(self.temp / "tasks.jsonl", lines([task(1)]))
        said = self.run_cli("census", "--tasks", str(export), "--sessions", str(self.sessions), ok=False,
                            env={"REPLAY_SANDBOXED": "1"})
        self.assertIn("network is reachable", said)


if __name__ == "__main__":
    unittest.main()
