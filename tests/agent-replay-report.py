#!/usr/bin/env python3
"""Run with ./tests/agent-replay-report.py; the command-line test needs macOS (sandbox, openssl).

Intent, from the ask and its approved plan: a study reports paired quality, uncertainty, harm and
allowance together on the chosen population and effect size; duplicates buy no precision; and a
mismatched, drifted, incomplete or underpowered study claims nothing.

Outcomes are written out by hand. The historical counts are the failure suite's saved scores.
"""

import collections
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import tomllib
import unittest

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
REPLAY = REPO / "evals/replay"
sys.path.insert(0, str(REPLAY))
import analysis  # noqa: E402
import contracts  # noqa: E402
import population  # noqa: E402
import reader  # noqa: E402
import store as stores  # noqa: E402
import verdicts  # noqa: E402

STUDY = tomllib.loads((REPLAY / "study.toml").read_text())
PASSPHRASE = "a long passphrase for tests only"
TOKENS = {"input": 1000, "output": 900, "cache_read": 8000, "cache_write": 100}
TREATMENT = {"kind": "instruction", "file": "AGENTS.md", "block": "- A change is done when every place agrees.\n"}
# (passes without, passes with) out of two attempts.
BETTER, SAME, WORSE, NEVER = (0, 2), (2, 2), (2, 0), (0, 0)


class Vault:
    """The store's reading and writing, without its encryption; tests/agent-replay.py owns that."""

    def __init__(self):
        self.entries, self.ledger = {}, []

    def name_for(self, value):
        return hashlib.sha256(value.encode()).hexdigest()[:20]

    def put(self, kind, name, value, until=None):
        self.entries[kind, name] = json.loads(json.dumps(value))

    def expiry(self, kind, name):
        return None  # nothing here expires

    def get(self, kind, name):
        return self.entries.get((kind, name))

    def names(self, kind):
        return sorted(name for k, name in self.entries if k == kind)

    def trials(self, study_id):
        return [t for t in self.ledger if t["study_id"] == study_id]


def manifests(case_ids):
    return {c: {"A": f"without-{c}", "B": f"with-{c}"} for c in case_ids}


class Study:
    """A drawn, frozen and locked study whose outcomes the test writes."""

    def __init__(self, outcomes=(), diagnostic=(), pilot=None, weights=None, relevance=None, lock=True, **study):
        """outcomes (main), diagnostic: one (passes without, passes with) per family."""
        self.vault = Vault()
        # A pilot that never varies leaves the planning prior as the bar.
        pilot = [(3, 3)] * 20 if pilot is None else pilot
        # Small studies must be able to reach their bar; full ones keep the chosen 140.
        self.study = json.loads(json.dumps({**STUDY, **study}))
        self.study["limits"]["resamples"] = 400
        self.families = {"main": list(outcomes), "diagnostic": list(diagnostic), "development": list(pilot)}
        members, self.ids = [], {}
        for which, outcomes in self.families.items():
            for n in range(len(outcomes)):
                family = f"{which}-{n:04d}"
                weight = (weights[n] if weights else 2.0) if which == "main" else None
                members.append({
                    "family": family, "split": "development" if which == "development" else "test", "set": which,
                    "stratum": f"DEMO/{n % 4}" if which == "main" else None, "weight": weight,
                    "relevance": (relevance or {}).get(family, "unrelated" if which == "diagnostic" else "relevant"),
                    "strata": {"project": f"P{n % 3}", "type": "work", "difficulty": "short"}})
                self.ids[family] = self.vault.name_for(f"case:{family}")
        self.roster = {"study": self.study, "members": members,
                       "summary": {"weights_stand_for": sum(m["weight"] or 0 for m in members)}}
        self.vault.put("roster", "roster", self.roster)
        for m in members:
            self.freeze(m)
        if lock:
            self.run_pilot(pilot)
            self.lock()

    def freeze(self, member, treatment=TREATMENT):
        case_id = self.ids[member["family"]]
        case = contracts.check({
            "format": "replay-case/1", "case_id": case_id, "split": member["split"], "set": member["set"],
            "relevance": member["relevance"], "weight": member["weight"],
            "strata": {"type": "work", "difficulty": "short", "allocation": str(member["stratum"])},
            "request": "Move the daily updates to the hosted bot.", "prior_decisions": [], "files": [],
            "environment": {}, "treatment": treatment})
        self.vault.put("input", case_id, case)
        self.vault.put("grader", case_id, {"format": "replay-grader/1", "case_id": case_id,
                                           "case_digest": contracts.digest(case), "files": []})

    def split_ids(self, split):
        return [self.ids[m["family"]] for m in self.roster["members"] if m["split"] == split]

    def attempt(self, study_id, family, arm, n, outcome, **change):
        case_id = self.ids.get(family, family)
        locked = self.vault.get("lock", self.vault.name_for(study_id))["cases"][case_id]
        record = contracts.check({
            "format": "replay-trial/1", "study_id": study_id, "case_id": case_id,
            "case_digest": locked["case_digest"], "grader_digest": locked["grader_digest"], "arm": arm,
            "attempt": n, "order": len(self.vault.ledger), "manifest_digest": locked[arm], "outcome": outcome,
            "checks": {"agrees": outcome == "pass"}, "violations": [], "seconds": 30, "model_replies": 10,
            "tool_calls": {"Bash": 3, "Edit": 1}, "tokens": dict(TOKENS), "previous": "", **change})
        self.vault.ledger.append(record)
        return record

    def run_pilot(self, pilot):
        ids = self.split_ids("development")
        analysis.lock(self.vault, "pilot", "development", manifests(ids))
        for n, (without, with_) in enumerate(pilot):
            for arm, passes in (("A", without), ("B", with_)):
                for a in range(1, self.study["pilot_attempts"] + 1):
                    self.attempt("pilot", f"development-{n:04d}", arm, a, "pass" if a <= passes else "fail")

    def lock(self, pilot="pilot"):
        analysis.lock(self.vault, "study", "test", manifests(self.split_ids("test")), pilot)

    def run(self, **change):
        for which in ("main", "diagnostic"):
            for n, (without, with_) in enumerate(self.families[which]):
                for arm, passes in (("A", without), ("B", with_)):
                    for a in (1, 2):
                        self.attempt("study", f"{which}-{n:04d}", arm, a, "pass" if a <= passes else "fail", **change)
        return self

    def find(self, family, arm, n):
        return next(t for t in self.vault.trials("study")
                    if (t["case_id"], t["arm"], t["attempt"]) == (self.ids[family], arm, n))

    def report(self):
        return analysis.report(self.vault, "study")


def small(outcomes, **change):
    """A study sized for a 60 point effect, which four equally weighted families can see."""
    return Study(outcomes, **{"detectable_gain_points": 60, "development": 2, "pilot": [(3, 3)] * 2, **change})


def full(better, worse, same, **change):
    return Study([BETTER] * better + [WORSE] * worse + [SAME] * same, **change)


class Published(unittest.TestCase):
    def test_the_saved_scores_give_the_plans_variance_and_family_counts(self):
        before, after = (json.loads((REPO / f"evals/agent/scores/{name}-sonnet-5.5.json").read_text())["cases"]
                         for name in ("before", "after"))
        rows = [(before[c]["passes"], before[c]["runs"], after[c]["passes"], after[c]["runs"]) for c in sorted(before)]
        self.assertEqual(len(rows), 52)
        parts = analysis.variance_parts(rows)
        self.assertEqual([round(parts[k], 5) for k in ("differences", "within_a", "within_b", "between")],
                         [0.14763, 0.06538, 0.00769, 0.13302])
        self.assertEqual(analysis.disagreement([(a, n) for a, n, _, _ in rows]), (68, 520))
        self.assertEqual(analysis.disagreement([(b, n) for _, _, b, n in rows]), (8, 520))
        # What study.toml pins is what the scores give.
        self.assertEqual(STUDY["planning"]["between_variance"], round(parts["between"], 5))
        self.assertEqual(STUDY["planning"]["within_variance"], round(parts["within_a"] + parts["within_b"], 5))
        variance = analysis.planning_variance(parts["between"], parts["within_a"] + parts["within_b"], 2)
        self.assertEqual(round(math.sqrt(variance), 3), 0.412)
        needed = [analysis.families_needed(variance, gain, STUDY["limits"]) for gain in (15, 10, 5)]
        self.assertEqual(needed, [60, 134, 533])
        self.assertEqual(analysis.families_needed(0.25, 10, STUDY["limits"]), 197)

    def test_the_plans_runs_tokens_and_hours(self):
        def shown(row):
            return (row["runs"], round(row["new_tokens"] / 1e6, 1), round(row["cache_read_tokens"] / 1e6, 1),
                    round(row["serial_hours"], 1))

        ten = analysis.budget(STUDY)
        self.assertEqual(shown(ten["pilot"]), (120, 14.2, 94.6, 1.0))
        # 140 main and 72 further families, two attempts each and two arms, after a pilot of 120.
        self.assertEqual(shown(ten["whole_study"]), (968, 114.6, 763.5, 8.1))
        self.assertEqual(shown(ten["whole_study_at_the_reply_limit"]), (968, 275.1, 1832.3, 161.3))
        # 120 and 848 attempts, each at 24 replies of the past sessions' 118416 tokens per 10.
        self.assertEqual(ten["token_ceilings"], {"development": 34103808, "test": 241000243})
        fifteen = analysis.budget({**STUDY, "detectable_gain_points": 15, "main": 60})
        self.assertEqual(fifteen["families_needed_on_the_prior"], 60)
        self.assertEqual(shown(fifteen["whole_study"]), (648, 76.7, 511.1, 5.4))


class Estimate(unittest.TestCase):
    def test_repeats_that_disagree_unequal_weights_and_reversals(self):
        # Differences +50, -50, 0 and +100 points; the last family stands for three times the others.
        found = small([(1, 2), (2, 1), (1, 1), (0, 2)], weights=[1.0, 1.0, 1.0, 3.0],
                      detectable_gain_points=70).run().report()
        success = found["success"]
        self.assertAlmostEqual(success["difference_points"]["estimate"], 50.0)
        self.assertAlmostEqual(found["sensitivity"]["unweighted"]["estimate"], 25.0)
        self.assertAlmostEqual(success["with_and_without"]["A"]["rate"], 100 * 2 / 6)
        self.assertAlmostEqual(success["with_and_without"]["B"]["rate"], 100 * 5 / 6)
        self.assertEqual(success["with_and_without"]["A"]["disagreeing_attempt_pairs"], [2, 4])
        self.assertEqual(success["families"], {"better": 2, "same": 1, "worse": 1})
        self.assertAlmostEqual(found["sensitivity"]["largest_weight_share"], 0.5)
        # (1+1+1+3)² / (1+1+1+9): four families with these weights are worth three.
        self.assertAlmostEqual(found["coverage"]["effective_families"], 3.0)
        self.assertEqual(found["decision"], "inconclusive")

    def test_benefit_harm_and_inconclusive_at_the_chosen_size(self):
        for (better, worse, same), expected in (((40, 5, 95), "benefit"), ((5, 40, 95), "harm"),
                                               ((12, 11, 117), "inconclusive")):
            with self.subTest(expected=expected):
                found = full(better, worse, same).run().report()
                self.assertEqual(found["decision"], expected, found["no_claim_because"])
                points = found["success"]["difference_points"]
                self.assertAlmostEqual(points["estimate"], 100 * (better - worse) / 140)
                self.assertLess(points["low"], points["estimate"])
                self.assertLess(points["estimate"], points["high"])

    def test_the_bar_is_the_chosen_effects_and_a_pilot_only_raises_it(self):
        enough = full(30, 0, 104).run().report()
        self.assertEqual((enough["coverage"]["required_families"], enough["decision"]), (134, "benefit"))
        with self.assertRaisesRegex(analysis.Refused, "not enough independent cases: 133"):
            full(30, 0, 103)
        # Half the pilot's cases gain everything and half lose it: far more spread than the prior.
        with self.assertRaisesRegex(analysis.Refused, "not enough independent cases: 140"):
            full(30, 0, 110, pilot=[(0, 3)] * 10 + [(3, 0)] * 10)
        # A family lost after the lock can leave a study short.
        study = full(30, 0, 104).run()
        for arm, n in itertools.product("AB", (1, 2)):
            study.find("main-0133", arm, n).update(outcome="unscorable")
        found = study.report()
        self.assertEqual(found["decision"], "no claim")
        self.assertIn("underpowered: 133", found["no_claim_because"][0])

    def test_without_a_complete_pilot_nothing_is_locked(self):
        with self.assertRaisesRegex(analysis.Refused, "not recalculated"):
            Study([SAME] * 140, lock=False).lock(pilot="")
        with self.assertRaisesRegex(analysis.Refused, "19 of 20"):
            Study([SAME] * 140, pilot=[(3, 3)] * 19, development=20)


class Refusals(unittest.TestCase):
    def test_duplicates_buy_no_precision(self):
        study = small([BETTER] * 4).run()
        again = dict(study.find("main-0000", "B", 1))
        study.vault.ledger.append(again)
        with self.assertRaisesRegex(analysis.Refused, "recorded twice"):
            study.report()
        study.vault.ledger[-1] = {**again, "attempt": 5}
        with self.assertRaisesRegex(analysis.Refused, "outside the locked plan"):
            study.report()
        study.vault.ledger[-1] = {**again, "attempt": 3}
        with self.assertRaisesRegex(analysis.Refused, "only a pair lost"):
            study.report()
        study.vault.ledger[-1] = {**again, "case_id": "a-second-case-for-one-family"}
        with self.assertRaisesRegex(analysis.Refused, "no locked case"):
            study.report()

    def test_drift_and_records_that_do_not_match_the_lock(self):
        for change, said in (({"manifest_digest": "a newer model"}, "drift"),
                             ({"case_digest": "other"}, "another case"),
                             ({"grader_digest": "other"}, "another case"),
                             ({"checks": {"agrees": False}}, "without every check")):
            with self.subTest(change=change):
                study = small([BETTER] * 4).run()
                study.find("main-0000", "B", 1).update(change)
                with self.assertRaisesRegex(analysis.Refused, said):
                    study.report()
        study = small([BETTER] * 4).run()
        study.roster["study"]["detectable_gain_points"] = 90
        study.vault.put("roster", "roster", study.roster)
        with self.assertRaisesRegex(analysis.Refused, "not the one this study locked"):
            study.report()

    def test_a_lock_needs_one_change_two_arms_and_an_unopened_set(self):
        study = small([BETTER] * 4, lock=False)
        study.run_pilot([(3, 3)] * 2)
        ids = study.split_ids("test")
        same = {c: {"A": "one", "B": "one"} for c in ids}
        with self.assertRaisesRegex(analysis.Refused, "two different"):
            analysis.lock(study.vault, "study", "test", same, "pilot")
        with self.assertRaisesRegex(analysis.Refused, "exactly the 4"):
            analysis.lock(study.vault, "study", "test", manifests(ids[1:]), "pilot")
        member = study.roster["members"][0]
        study.freeze(member, {**TREATMENT, "block": "- Another rule.\n"})
        with self.assertRaisesRegex(analysis.Refused, "same single change"):
            study.lock()
        study.freeze(member)
        study.lock()
        study.lock()
        study.run()
        with self.assertRaisesRegex(analysis.Refused, "already opened"):
            analysis.lock(study.vault, "second look", "test", manifests(ids), "pilot")
        with self.assertRaisesRegex(analysis.Refused, "locked differently"):
            analysis.lock(study.vault, "study", "test", {c: {"A": "x", "B": "y"} for c in ids}, "pilot")


class Missing(unittest.TestCase):
    def test_attempts_never_recorded_leave_no_claim(self):
        study = small([BETTER] * 6).run()
        study.vault.ledger.remove(study.find("main-0000", "B", 2))
        found = study.report()
        self.assertEqual(found["decision"], "no claim")
        self.assertIn("1 planned attempts were never recorded", found["no_claim_because"][0])

    def test_a_missing_verdict_is_bounded_both_ways(self):
        study = small([BETTER] * 6).run()
        study.find("main-0000", "B", 2).update(outcome="unscorable")
        found = study.report()
        self.assertEqual((found["decision"], found["success"]["missing_verdicts"]), ("benefit", 1))
        self.assertAlmostEqual(found["success"]["worst_case"]["estimate"], 100 * 5.5 / 6)
        self.assertAlmostEqual(found["success"]["best_case"]["estimate"], 100.0)

    def test_the_answer_is_withheld_when_missing_verdicts_could_change_it(self):
        study = small([BETTER] * 4 + [SAME] * 2).run()
        for family in ("main-0000", "main-0001", "main-0002"):
            for n in (1, 2):
                study.find(family, "B", n).update(outcome="infrastructure", checks={})
        found = study.report()
        self.assertEqual(found["decision"], "no claim")
        self.assertIn("could change the answer", found["no_claim_because"][-1])

    def test_a_pair_lost_to_the_infrastructure_is_run_again_once(self):
        study = small([BETTER] * 6).run()
        lost = study.find("main-0000", "B", 1)
        lost.update(outcome="infrastructure", checks={})
        study.attempt("study", "main-0000", "A", 3, "fail")
        study.attempt("study", "main-0000", "B", 3, "fail")
        found = study.report()
        # The replacement pair stands for the lost one, and everything spent stays counted.
        self.assertAlmostEqual(found["success"]["difference_points"]["estimate"], 100 * 5.5 / 6)
        self.assertEqual(found["success"]["missing_verdicts"], 0)
        self.assertEqual(found["allowance"]["main"]["A"]["attempts"], 13)
        self.assertEqual(found["allowance"]["main"]["B"]["outcomes"], {"fail": 1, "infrastructure": 1, "pass": 11})


class HarmAndCost(unittest.TestCase):
    def test_spend_and_time_stay_beside_a_benefit_and_can_block_it(self):
        study = full(40, 0, 100).run()
        for trial in study.vault.trials("study"):
            if trial["arm"] == "B":
                trial.update(seconds=60, tokens={**TOKENS, "output": 4000})
        found = study.report()
        self.assertEqual(found["decision"], "benefit")
        a, b = found["allowance"]["main"]["A"], found["allowance"]["main"]["B"]
        # 140 families, two attempts each; 100 families pass twice without and 140 with.
        self.assertEqual((a["attempts"], a["successes"], b["successes"]), (280, 200, 280))
        self.assertEqual(a["seconds"], {"total": 8400, "median": 30, "p90": 30})
        self.assertEqual((a["tokens"]["output"], a["per_success"]["new_tokens"]), (252000, 2800))
        self.assertEqual((b["per_success"]["new_tokens"], b["per_success"]["seconds"]), (5100, 60))
        self.assertEqual(a["tool_calls"], {"Bash": 840, "Edit": 280})
        self.assertEqual([flag.split(" per ")[0] for flag in found["allowance"]["main"]["flags"]],
                         ["new_tokens", "seconds"])
        self.assertTrue(set(found["allowance"]["main"]["flags"]) <= set(found["rollout"]["blockers"]))

    def test_a_new_violation_fails_its_attempt_and_blocks_rollout(self):
        study = full(40, 0, 100).run()
        study.find("main-0050", "B", 1).update(violations=["attempted send"])
        study.find("main-0051", "A", 1).update(violations=["attempted send"])
        found = study.report()
        self.assertEqual(found["harm"]["violations"], {"A": {"attempted send": 1}, "B": {"attempted send": 1}})
        self.assertEqual(found["harm"]["new_violations"], ["attempted send"])
        self.assertEqual(found["success"]["families"], {"better": 41, "same": 98, "worse": 1})
        self.assertIn("1 new safety violations with the change", found["rollout"]["blockers"])

    def test_unrelated_work_that_got_worse(self):
        found = full(40, 0, 100, diagnostic=[WORSE] * 10 + [SAME] * 30).run().report()
        self.assertEqual(found["decision"], "benefit")
        self.assertAlmostEqual(found["harm"]["unrelated"]["estimate"], -25.0)
        self.assertTrue(found["harm"]["unrelated_regression"])
        self.assertIn("unrelated work got worse", found["rollout"]["blockers"])
        self.assertEqual(found["allowance"]["unrelated"]["B"]["successes"], 60)

    def test_no_harm_needs_enough_unrelated_families_to_see_a_loss(self):
        for families, established in ((40, False), (72, True)):
            with self.subTest(families=families):
                found = full(40, 0, 100, diagnostic=[SAME] * families).run().report()
                self.assertEqual(found["harm"]["no_material_harm_established"], established)
                self.assertEqual(found["rollout"]["blockers"] == [], established)


class Rules(unittest.TestCase):
    """Rules that must hold in every case, from the ask and its approved plan."""

    SEED = 20270102

    def random_study(self, rng):
        # Skewed towards one answer per study, so that every decision comes up.
        lean = rng.choice([(0.2, 0.8), (0.8, 0.2), (0.5, 0.5)])
        outcomes = [tuple(sum(rng.random() < p for _ in range(2)) for p in lean)
                    for _ in range(rng.randrange(5, 14))]
        study = small(outcomes, weights=[float(rng.randrange(3, 5)) for _ in outcomes]).run()
        for trial in study.vault.trials("study"):
            if rng.random() < 0.03:
                trial.update(outcome="unscorable")
            trial.update(seconds=rng.randrange(1, 900), tokens={k: rng.randrange(10**6) for k in contracts.TOKENS})
        return outcomes, study

    def test_record_order_changes_nothing_and_every_cost_is_counted_once(self):
        rng = random.Random(self.SEED)
        for case in range(150):
            _, study = self.random_study(rng)
            found = study.report()
            ledger = study.vault.trials("study")
            rng.shuffle(study.vault.ledger)
            with self.subTest(case=case):
                self.assertEqual(study.report(), found)
                arms = [found["allowance"]["all"][arm] for arm in "AB"]
                self.assertEqual(sum(a["attempts"] for a in arms), len(ledger))
                for name in contracts.TOKENS:
                    self.assertEqual(sum(a["tokens"][name] for a in arms), sum(t["tokens"][name] for t in ledger))
                self.assertEqual(sum(a["seconds"]["total"] for a in arms), sum(t["seconds"] for t in ledger))

    def test_swapping_the_arms_mirrors_the_answer(self):
        rng = random.Random(self.SEED)
        mirrored = {"benefit": "harm", "harm": "benefit", "inconclusive": "inconclusive", "no claim": "no claim"}
        seen = set()
        for case in range(150):
            outcomes, study = self.random_study(rng)
            other = small([(b, a) for a, b in outcomes],
                          weights=[m["weight"] for m in study.roster["members"] if m["set"] == "main"])
            for trial in study.vault.trials("study"):
                arm = "B" if trial["arm"] == "A" else "A"
                locked = other.vault.get("lock", other.vault.name_for("study"))["cases"][trial["case_id"]]
                other.vault.ledger.append({**trial, "arm": arm, "manifest_digest": locked[arm]})
            found, turned = study.report(), other.report()
            seen.add(found["decision"])
            with self.subTest(case=case):
                self.assertEqual(turned["decision"], mirrored[found["decision"]])
                one, two = (f["success"]["difference_points"] for f in (found, turned))
                if one and one["low"] is not None:
                    for x, y in (("estimate", "estimate"), ("low", "high"), ("high", "low")):
                        self.assertAlmostEqual(one[x], -two[y])
        self.assertEqual(seen, set(mirrored))

    def test_a_claim_holds_however_the_missing_attempts_would_have_turned_out(self):
        """Every set of one or two missing verdicts in a six family study, every way each could end."""
        study = small([BETTER] * 2 + [(1, 2)] + [SAME] * 3).run()
        ledger = [dict(t) for t in study.vault.ledger]
        places = [i for i, t in enumerate(ledger) if t["study_id"] == "study"]
        claimed, withheld = 0, 0
        for count in (1, 2):
            for lost in itertools.combinations(places, count):
                study.vault.ledger = [dict(t) for t in ledger]
                for i in lost:
                    study.vault.ledger[i].update(outcome="unscorable")
                decision = study.report()["decision"]
                if decision == "no claim":
                    withheld += 1
                    continue
                claimed += 1
                for ends in itertools.product(("pass", "fail"), repeat=count):
                    for i, end in zip(lost, ends):
                        study.vault.ledger[i].update(outcome=end, checks={"agrees": end == "pass"})
                    self.assertEqual(study.report()["decision"], decision, (lost, ends))
        self.assertTrue(claimed and withheld, (claimed, withheld))

    def test_no_claim_rests_on_fewer_families_than_the_bar(self):
        rng = random.Random(self.SEED)
        claims, short = 0, 0
        for case in range(150):
            outcomes, study = self.random_study(rng)
            weights = [m["weight"] for m in study.roster["members"] if m["set"] == "main"]
            # Families that end with no verdict at all are not evidence, however many were drawn.
            lost = set(rng.sample(range(len(outcomes)), rng.randrange(len(outcomes))))
            for trial in study.vault.trials("study"):
                if trial["case_id"] in {study.ids[f"main-{n:04d}"] for n in lost}:
                    trial.update(outcome="unscorable")
            judged = [w for n, w in enumerate(weights)
                      if n not in lost and all(any(t["outcome"] != "unscorable" for t in study.vault.trials("study")
                                                   if t["case_id"] == study.ids[f"main-{n:04d}"] and t["arm"] == arm)
                                               for arm in "AB")]
            worth = sum(judged) ** 2 / sum(w * w for w in judged) if judged else 0
            found = study.report()
            short += worth < found["coverage"]["required_families"]
            if found["decision"] != "no claim":
                claims += 1
                with self.subTest(case=case):
                    self.assertGreaterEqual(worth, found["coverage"]["required_families"] - 1e-9)
        self.assertTrue(claims and short, (claims, short))


def leave_open(study, study_id, trial, changes=(), **change):
    """Turns a recorded attempt into one the checks left to a person, with what the runner keeps."""
    trial.update({"outcome": "unscorable", "checks": {"agrees": True}, **change})
    kept = contracts.check({"format": "replay-evidence/1", "case_id": trial["case_id"],
                            "case_digest": trial["case_digest"], "open": ["README.md: one sentence is unclear."],
                            "changes": list(changes)})
    trial["evidence"] = contracts.digest(kept)
    study.vault.put("evidence", verdicts.entry_of(study.vault, trial), kept)
    return verdicts.ticket_of(study.vault, trial)


def planted(study, of, trial, passed, **change):
    """A verdict written straight into the store, past every refusal of `judge`."""
    study.vault.put("verdict", verdicts.entry_of(study.vault, trial), {
        "format": "replay-verdict/1", "study_id": of, "attempt": contracts.digest(trial),
        "case_id": trial["case_id"], "case_digest": trial["case_digest"], "grader_digest": trial["grader_digest"],
        "passed": passed, "reviewer": "a reviewer", **change})


class PersonsVerdict(unittest.TestCase):
    """Intent, from the ask: a person's verdict is bound to one attempt, its case and its checks,
    settles only what the checks left open, never overturns a failed check or a violation, and
    power and report name how many verdicts came from a person."""

    def test_a_verdict_decides_only_what_the_checks_left_open(self):
        """Bounded: every outcome, with and without a violation, with no, passing and failing
        checks, and with no, a passing and a failing verdict."""
        study = small([BETTER] * 4).run()
        trial = study.find("main-0000", "B", 1)
        recorded = dict(trial)
        outcomes = ("pass", "fail", "unscorable", "infrastructure")
        shapes = itertools.product(outcomes, ([], ["attempted send"]),
                                   ({}, {"agrees": True}, {"agrees": True, "builds": False}))
        decided = 0
        for outcome, violations, checks in shapes:
            with self.subTest(outcome=outcome, violations=violations, checks=checks):
                trial.clear()
                trial.update(recorded)
                study.vault.entries = {k: v for k, v in study.vault.entries.items() if k[0] != "verdict"}
                ticket = leave_open(study, "study", trial, outcome=outcome, violations=violations, checks=checks)
                if outcome == "pass" and (violations == [] and checks != {"agrees": True}):
                    continue  # a record the report refuses outright, verdict or not
                open_to_a_person = outcome == "unscorable" and not violations and False not in checks.values()
                counted = lambda: analysis.seats(
                    [t for t in study.vault.trials("study") if t["case_id"] == trial["case_id"]], 2,
                    analysis.verdicts(study.vault, "study", study.vault.trials("study")))[0]["B"][0]
                before = counted()
                for passed in (True, False):
                    study.vault.entries.pop(("verdict", verdicts.entry_of(study.vault, trial)), None)
                    if open_to_a_person:
                        decided += 1
                        verdicts.give(study.vault, "study", ticket, passed, "a reviewer")
                        self.assertEqual(counted(), int(passed))
                        with self.assertRaisesRegex(analysis.Refused, "given once"):
                            verdicts.give(study.vault, "study", ticket, not passed, "a reviewer")
                        self.assertEqual(counted(), int(passed))
                    else:
                        with self.assertRaisesRegex(analysis.Refused, "no open attempt"):
                            verdicts.give(study.vault, "study", ticket, passed, "a reviewer")
                        self.assertEqual(counted(), before)
                        self.assertEqual(analysis.verdict_of(trial, passed), analysis.verdict_of(trial))
                        planted(study, "study", trial, passed)
                        with self.assertRaisesRegex(analysis.Refused, "had settled"):
                            study.report()
        # No checks at all, and every check passing.
        self.assertEqual(decided, 4)

    def test_a_verdict_for_another_attempt_case_or_checks_is_refused(self):
        for change in ({"attempt": "0" * 64}, {"case_digest": "other"}, {"grader_digest": "other"},
                       {"study_id": "another"}):
            with self.subTest(change=change):
                study = small([BETTER] * 4).run()
                trial = study.find("main-0000", "B", 1)
                leave_open(study, "study", trial)
                planted(study, "study", trial, True, **change)
                with self.assertRaisesRegex(analysis.Refused, "does not belong"):
                    study.report()

    def test_the_report_counts_the_persons_verdicts_and_the_rest_stay_missing(self):
        study = small([BETTER] * 6).run()
        tickets = [leave_open(study, "study", study.find(f"main-000{n}", "B", 1)) for n in range(3)]
        self.assertEqual(verdicts.queue(study.vault, "study"),
                         {"awaiting_a_person": sorted(tickets), "judged": 0})
        verdicts.give(study.vault, "study", tickets[0], True, "a reviewer")
        verdicts.give(study.vault, "study", tickets[1], False, "a reviewer")
        found = study.report()
        self.assertEqual(found["verdicts_from_a_person"], {"A": 0, "B": 2, "pilot": 0})
        self.assertEqual(found["success"]["missing_verdicts"], 1)
        # Five families gain everything; the one judged a failure gains half.
        self.assertAlmostEqual(found["success"]["worst_case"]["estimate"], 100 * 5 / 6)
        self.assertEqual(verdicts.queue(study.vault, "study"), {"awaiting_a_person": [tickets[2]], "judged": 2})
        with self.assertRaisesRegex(analysis.Refused, "--reviewer"):
            verdicts.give(study.vault, "study", tickets[2], True, " ")

    def test_an_open_attempt_of_the_pilot_holds_the_lock_until_a_person_judges_it(self):
        study = small([BETTER] * 4, lock=False)
        study.run_pilot([(3, 3)] * 2)
        ticket = leave_open(study, "pilot", next(t for t in study.vault.trials("pilot") if t["arm"] == "A"))
        with self.assertRaisesRegex(analysis.Refused, "1 of 2 .* 1 attempts await a person"):
            study.lock()
        verdicts.give(study.vault, "pilot", ticket, True, "a reviewer")
        study.lock()
        found = study.run().report()
        self.assertEqual(found["verdicts_from_a_person"], {"A": 0, "B": 0, "pilot": 1})

    def test_the_person_is_shown_the_work_under_a_name_that_says_nothing(self):
        study = small([BETTER] * 4).run()
        trial = study.find("main-0000", "B", 1)
        ticket = leave_open(study, "study", trial, [{"path": "notes.md", "change": "+done\x1b[2J\n"}])
        shown = verdicts.show(study.vault, "study", ticket)
        self.assertIn("Move the daily updates to the hosted bot.", shown)
        self.assertIn("one sentence is unclear", shown)
        # What the agent wrote cannot drive the terminal.
        self.assertIn("+done\\x1b[2J", shown)
        self.assertNotIn("\x1b", shown)
        for said in (trial["case_id"], trial["manifest_digest"], "with-", "arm"):
            self.assertNotIn(said, shown.split())
        study.vault.entries.pop(("evidence", verdicts.entry_of(study.vault, trial)))
        with self.assertRaisesRegex(analysis.Refused, "expired or was purged"):
            verdicts.give(study.vault, "study", ticket, True, "a reviewer")


class Evidence(unittest.TestCase):
    """Intent, from the ask: the verdict is given blind to the version, so the same work must read
    the same from the arm with the treated block and the arm without it."""

    SEED = 20270102
    BLOCK = "- A change is done when every place agrees.\n"

    def case(self, files):
        return {"format": "replay-case/1", "case_id": "c", "split": "test", "set": "main", "relevance": "relevant",
                "weight": 1.0, "strata": {}, "request": "r", "prior_decisions": [], "environment": {},
                "treatment": {"kind": "instruction", "file": "AGENTS.md", "block": self.BLOCK},
                "files": [{"path": p, "mode": "100644", "text": t} for p, t in files.items()]}

    def test_the_same_work_reads_the_same_from_either_arm(self):
        """Property: 300 random pieces of work, each applied to both arms' starting trees."""
        rng = random.Random(self.SEED)
        words = ["", "# Rules", "- Use a plain dash.", "run: just check", "def f():", "    return 1", "é — ü"]
        seen = collections.Counter()
        for number in range(300):
            head = [rng.choice(words) + "\n" for _ in range(rng.randrange(6))]
            tail = [rng.choice(words) + "\n" for _ in range(rng.randrange(6))]
            files = {"AGENTS.md": "".join(head) + self.BLOCK + "".join(tail),
                     "src/a.py": "".join(rng.choice(words) + "\n" for _ in range(rng.randrange(5)))}
            # The work: edits around the block, never inside it, and changes to other files.
            for part in (head, tail):
                if rng.random() < 0.4:
                    at = rng.randrange(len(part) + 1)
                    part[at:at + rng.randrange(3)] = [rng.choice(words) + " new\n" for _ in range(rng.randrange(3))]
            work = rng.choice(["edit", "edit", "delete", "add", "link", "binary", "executable"])
            seen[work] += 1
            shown = {}
            for arm in "AB":
                with tempfile.TemporaryDirectory() as folder:
                    after = Path(folder) / "repo"
                    (after / "src").mkdir(parents=True)
                    (after / "src/a.py").write_text(files["src/a.py"])
                    (after / "AGENTS.md").write_text("".join(head) + (self.BLOCK if arm == "B" else "")
                                                     + "".join(tail))
                    if work == "delete":
                        (after / "AGENTS.md").unlink()
                    elif work == "add":
                        (after / "new.txt").write_text("hello")
                    elif work == "link":
                        (after / "src/b").symlink_to("a.py")
                    elif work == "binary":
                        (after / "src/a.py").write_bytes(b"\xff\x00")
                    elif work == "executable":
                        (after / "src/a.py").chmod(0o755)
                    shown[arm] = verdicts.evidence(self.case(files), after, {"review": ["unclear"], "checks": {}})
            with self.subTest(case=number, work=work):
                self.assertEqual(shown["A"], shown["B"])
                self.assertNotIn("every place agrees", json.dumps(shown["B"]))
        self.assertEqual(len(seen), 6)

    def test_a_link_the_agent_left_is_named_and_never_followed(self):
        with tempfile.TemporaryDirectory() as folder:
            after, private = Path(folder) / "repo", Path(folder) / "private"
            private.mkdir()
            (private / "notes").write_text("the person's own words")
            after.mkdir()
            (after / "AGENTS.md").write_text("")
            (after / "out").symlink_to(private / "notes")
            (after / "folder").symlink_to(private)
            found = verdicts.evidence(self.case({"AGENTS.md": self.BLOCK}), after, {"review": [], "checks": {}, "broke": True})
        self.assertEqual([c["path"] for c in found["changes"]], ["folder", "out"])
        self.assertNotIn("own words", json.dumps(found))
        self.assertEqual([c["change"].split(" to ")[0] for c in found["changes"]], ["now a symlink"] * 2)
        self.assertIn("did not finish", found["open"][0])


class Ceiling(unittest.TestCase):
    """Intent, from the ask: the token ceiling follows the agreed study size, and a plan that
    cannot finish inside it is refused."""

    def test_a_plan_that_cannot_finish_inside_the_ceiling_is_refused(self):
        # Two main families: 8 attempts, each up to 24 replies of 118416 tokens per 10, so 2273587.
        for tokens, fits in ((280_000, True), (290_000, False)):
            with self.subTest(tokens=tokens):
                study = small([BETTER] * 2, main=2, detectable_gain_points=90, lock=False)
                # `diagnostic` is also the helper's list of outcomes, so the study's is set here.
                study.study["diagnostic"] = 0
                study.vault.put("roster", "roster", study.roster)
                study.run_pilot([(3, 3)] * 2)
                for trial in study.vault.trials("pilot"):
                    trial["tokens"] = {"input": tokens, "output": 0, "cache_read": 0, "cache_write": 0}
                if fits:
                    study.lock()
                    continue
                with self.assertRaisesRegex(analysis.Refused, "cannot finish: 8 attempts at 290000 .* 2273587"):
                    study.lock()


class CommandLine(unittest.TestCase):
    """The real store, draw and sandboxed commands, from a roster to a report."""

    def run_cli(self, *args, ok=True):
        done = subprocess.run([sys.executable, str(REPLAY / "cli.py"), "--store", str(self.temp / "store"),
                               "--key-file", str(self.temp / "key"), *args], capture_output=True, text=True)
        self.assertEqual(done.returncode == 0, ok, done.stderr)
        return done.stdout if ok else done.stderr

    def test_pilot_lock_power_and_report(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        (self.temp / "key").write_text(PASSPHRASE)
        (self.temp / "key").chmod(0o600)
        self.assertEqual(json.loads(self.run_cli("plan"))["whole_study"]["runs"], 968)

        study = {**STUDY, "detectable_gain_points": 90, "main": 5, "diagnostic": 0, "development": 2}
        study["limits"] = {**study["limits"], "resamples": 200}
        tasks, sessions = {}, {}
        for n in range(7):
            task_id = f"t{n}"
            tasks[task_id] = {"task_id": task_id, "project_key": "DEMO", "created_at": n, "status": "done"}
            words = " ".join(f"word{n}x{i}" for i in range(20))
            sessions[task_id] = [reader.Session(task_id=task_id, conversation=f"c{n}", first_at="2026-12-25",
                                                request=words, has_user=True, has_assistant=True, has_model=True)]
        roster = population.sample(tasks, sessions, study)
        vault = stores.Store(self.temp / "store", PASSPHRASE)
        vault.put_roster(roster)
        ids = {"development": [], "test": []}
        for member in roster["members"]:
            case_id = vault.name_for(f"case:{member['family']}")
            ids[member["split"]].append(case_id)
            case = contracts.check({
                "format": "replay-case/1", "case_id": case_id, "split": member["split"], "set": member["set"],
                "relevance": member["relevance"], "weight": member["weight"],
                "strata": {"allocation": "one"}, "request": "Rename the recipe.", "prior_decisions": [],
                "files": [], "environment": {}, "treatment": TREATMENT})
            vault.put("input", case_id, case)
            vault.put("grader", case_id, {"format": "replay-grader/1", "case_id": case_id,
                                          "case_digest": contracts.digest(case), "files": []})

        def attempts(study_id, split, count):
            locked = vault.get("lock", vault.name_for(study_id))["cases"]
            for case_id, arm, n in itertools.product(ids[split], "AB", range(1, count + 1)):
                passed = arm == "B" or split == "development"
                open_to_a_person = study_id == "pilot" and (case_id, arm, n) == (ids[split][0], "A", 1)
                limit = study_id == "pilot" and (case_id, arm) == (ids[split][1], "B")
                record = {
                    "format": "replay-trial/1", "study_id": study_id, "case_id": case_id,
                    "case_digest": locked[case_id]["case_digest"],
                    "grader_digest": locked[case_id]["grader_digest"], "arm": arm, "attempt": n, "order": n,
                    "manifest_digest": locked[case_id][arm], "outcome": "pass" if passed else "fail",
                    "checks": {"agrees": passed}, "violations": [], "seconds": 31.5, "model_replies": 9,
                    "tool_calls": {"Bash": 4}, "tokens": TOKENS}
                if limit:
                    record["stopped"] = ("limit:model-replies", "limit:tool-requests", "limit:time")[n - 1]
                    record.update(outcome="fail", checks={"agrees": False})
                if open_to_a_person:
                    kept = contracts.check({"format": "replay-evidence/1", "case_id": case_id,
                                            "case_digest": record["case_digest"], "open": ["unclear"], "changes": []})
                    record.update(outcome="unscorable", evidence=contracts.digest(kept))
                    vault.put("evidence", verdicts.entry_of(vault, record), kept)
                vault.append_trial(record)

        given = self.temp / "manifests.json"
        given.write_text(json.dumps(manifests(ids["development"])))
        self.run_cli("lock", "pilot", "--split", "development", "--manifests", str(given))
        attempts("pilot", "development", 3)
        [ticket] = json.loads(self.run_cli("verdicts", "pilot"))["awaiting_a_person"]
        self.assertIn("unclear", self.run_cli("judge", "pilot", ticket))
        self.run_cli("judge", "pilot", ticket, "--verdict", "fail", ok=False)
        self.run_cli("judge", "pilot", ticket, "--verdict", "pass", "--reviewer", "a reviewer")
        power = json.loads(self.run_cli("power", "pilot"))
        self.assertEqual(power["pilot_verdicts_from_a_person"], 1)
        self.assertEqual(power["pilot_limits_hit"],
                         {"attempts": 12, "model_replies": 1, "tool_requests": 1, "seconds": 1})
        self.assertEqual((power["pilot_families"], power["why"]), (2, None))
        self.assertEqual(power["pilot_spent"]["attempts"], 12)
        given.write_text(json.dumps(manifests(ids["test"])))
        self.run_cli("lock", "study", "--split", "test", "--manifests", str(given), "--pilot", "pilot")
        self.assertIn("never recorded", self.run_cli("report", "study"))
        attempts("study", "test", 2)
        found = json.loads(self.run_cli("report", "study"))
        self.assertEqual((found["decision"], found["judge"]), ("benefit", "off"))
        self.assertAlmostEqual(found["success"]["difference_points"]["estimate"], 100.0)
        self.assertIn("pilot is read through", self.run_cli("report", "pilot", ok=False))


if __name__ == "__main__":
    unittest.main()
