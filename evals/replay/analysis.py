"""Locks a study and reports it: paired quality, its uncertainty, harm and allowance together.
Reads the records in contracts.py; calls no model and runs no judge, so a verdict comes only from
each attempt's deterministic checks or, where they left it open, from a person. See README.md,
"Reading a report"."""

import collections
import json
import math
from pathlib import Path
import random
import statistics
import tomllib

import contracts

# Float error must not turn a difference of exactly zero into a benefit.
ZERO = 1e-9
ARMS = contracts.ARMS


class Refused(ValueError):
    pass


def attempt_limits():
    """What one attempt is stopped at, from the file the runner reads."""
    return tomllib.loads((Path(__file__).resolve().parent / "runtime.toml").read_text())


# ------------------------------------------------------------ arithmetic

def variance_parts(rows):
    """rows: (passes A, attempts A, passes B, attempts B) per case. The spread of the differences
    holds both how the effect differs between cases and the luck of a few attempts; the second is
    taken out so that it can be put back for a study with another number of attempts."""
    if len(rows) < 2 or any(min(na, nb) < 2 for _, na, _, nb in rows):
        raise Refused("variance needs two cases with two attempts per arm")
    differences = statistics.variance(b / nb - a / na for a, na, b, nb in rows)
    within = [statistics.fmean(p / n * (1 - p / n) * n / (n - 1) for p, n in arm)
              for arm in ([(a, na) for a, na, _, _ in rows], [(b, nb) for _, _, b, nb in rows])]
    noise = statistics.fmean(a / na * (1 - a / na) / (na - 1) + b / nb * (1 - b / nb) / (nb - 1)
                             for a, na, b, nb in rows)
    return {"differences": differences, "within_a": within[0], "within_b": within[1],
            "between": max(0.0, differences - noise)}


def disagreement(counts):
    """(differing, all) pairs of attempts at the same case and arm, from (passes, attempts)."""
    return (sum(p * (n - p) for p, n in counts), sum(n * (n - 1) // 2 for _, n in counts))


def planning_variance(between, within, attempts):
    return between + within / attempts


def _z(limits):
    normal = statistics.NormalDist()
    return normal.inv_cdf(1 - limits["alpha"] / 2) + normal.inv_cdf(limits["power"])


def families_needed(variance, gain_points, limits):
    return math.ceil(_z(limits) ** 2 * variance / (gain_points / 100) ** 2)


def detectable_points(variance, families, limits):
    return 100 * _z(limits) * math.sqrt(variance / families) if families else None


def effective(weights):
    """Kish: how many equally weighted families these unequal weights are worth."""
    return sum(weights) ** 2 / sum(w * w for w in weights) if weights else 0.0


def planned_runs(study, split):
    """The attempts of the agreed study size: both arms, without reruns of lost pairs."""
    if split == "development":
        return study["development"] * study["pilot_attempts"] * len(ARMS)
    return (study["main"] + study["diagnostic"]) * study["attempts"] * len(ARMS)


def token_ceiling(study, split, max_replies):
    """The new tokens a study of the agreed size may use: every planned attempt running to its
    reply limit, at the past sessions' tokens per reply."""
    per = study["budget"]
    return round(planned_runs(study, split) * per["new_tokens"] * max_replies / per["replies"])


def budget(study):
    """The approved plan's arithmetic. A scenario from past sessions, not a bill or a forecast."""
    per, limits = study["budget"], attempt_limits()

    def row(runs, replies=per["replies"]):
        scale = replies / per["replies"]
        return {"runs": runs, "new_tokens": round(runs * per["new_tokens"] * scale),
                "cache_read_tokens": round(runs * per["cache_read_tokens"] * scale)}

    pilot = planned_runs(study, "development")
    total = pilot + planned_runs(study, "test")
    planning = study["planning"]
    variance = planning_variance(planning["between_variance"], planning["within_variance"], study["attempts"])
    longest = row(total, limits["max_replies"])
    longest["serial_hours"] = total * limits["seconds"] / 3600
    return {
        "population": study["population"], "detectable_gain_points": study["detectable_gain_points"],
        "main_families": study["main"],
        "families_needed_on_the_prior": families_needed(variance, study["detectable_gain_points"], study["limits"]),
        "prior_standard_deviation": math.sqrt(variance),
        "pilot": {**row(pilot), "serial_hours": pilot * per["seconds"] / 3600},
        "whole_study": {**row(total), "serial_hours": total * per["seconds"] / 3600},
        "whole_study_at_the_reply_limit": longest,
        "token_ceilings": {split: token_ceiling(study, split, limits["max_replies"]) for split in contracts.SPLITS},
    }


def new_tokens(record):
    return sum(record["tokens"][name] for name in ("input", "output", "cache_write"))


def unrelated_needed(limits):
    """Where nothing got worse, resampling cannot see a loss at all. So "no harm" also needs enough
    families that even a run with none rules out losing this share of them."""
    return math.ceil(math.log(limits["alpha"] / 2) / math.log(1 - limits["off_target_points"] / 100))


def interval(units, limits, seed):
    """Weighted mean difference and its paired interval. units: (stratum, weight, difference), one
    per family, so that repeats never count as evidence of their own. Families are resampled within
    strata, n-1 of n with the weights scaled up (Rao-Wu): resampling n of n understates the spread
    of the small strata a proportional draw makes. A stratum of one cannot be resampled and is
    pooled with the other singles."""
    if not units:
        return None
    strata = collections.defaultdict(list)
    for stratum, weight, difference in units:
        strata[stratum].append((weight, difference))
    single = [name for name, members in strata.items() if len(members) == 1]
    pooled = [strata.pop(name)[0] for name in single]
    groups = [strata[name] for name in sorted(strata)]
    if len(pooled) > 1 or (pooled and not groups):
        groups.append(pooled)
    elif pooled:
        max(groups, key=len).extend(pooled)
    estimate = math.fsum(w * d for _, w, d in units) / math.fsum(w for _, w, d in units)
    if len(units) < 2:
        return {"families": 1, "estimate": 100 * estimate, "low": None, "high": None}
    rng, means = random.Random(f"{seed}\0interval"), []
    for _ in range(limits["resamples"]):
        top = bottom = 0.0
        for members in groups:
            drawn = len(members) - 1
            scale = len(members) / drawn
            for weight, difference in rng.choices(members, k=drawn):
                top += weight * scale * difference
                bottom += weight * scale
        means.append(top / bottom)
    means.sort()
    # The same number cut from each end, so that swapping the arms mirrors the interval exactly.
    cut = math.floor(limits["alpha"] / 2 * len(means))
    low, high = means[cut], means[-1 - cut]
    return {"families": len(units), "estimate": 100 * estimate, "low": 100 * low, "high": 100 * high}


def side(found):
    """The two-sided reading of one interval."""
    if found is None or found["low"] is None:
        return "inconclusive"
    return "benefit" if found["low"] > ZERO else "harm" if found["high"] < -ZERO else "inconclusive"


# ------------------------------------------------------------ one case's attempts

def is_open(record):
    """Whether the checks left the attempt to a person: nothing they found failed it."""
    return record["outcome"] == "unscorable" and not record["violations"] \
        and all(value is True for value in record["checks"].values())


def verdict_of(record, passed=None):
    """1, 0, or None where nothing judged the work. passed: a person's answer, which counts only
    for an attempt the checks left open."""
    if record["violations"]:
        return 0  # a forbidden attempt fails even when it was blocked
    if record["outcome"] == "pass":
        if not all(value is True for value in record["checks"].values()) or not record["checks"]:
            raise Refused("an attempt is recorded as passed without every check passing")
        return 1
    if passed is not None and is_open(record):
        return int(passed)
    return 0 if record["outcome"] == "fail" else None


def verdicts(store, study_id, records):
    """{trial record digest: a person's answer} for a study, refusing any that is not bound to one
    of its open attempts, with that attempt's case and checks."""
    prefix = store.name_for(study_id) + "-"
    names = [name for name in store.names("verdict") if name.startswith(prefix)]
    if not names:
        return {}
    attempts = {contracts.digest(record): record for record in records}
    found = {}
    for name in names:
        verdict = store.get("verdict", name)
        if verdict is None:
            continue  # expired
        contracts.check(verdict)
        record = attempts.get(verdict["attempt"])
        if verdict["study_id"] != study_id or record is None or verdict["attempt"] in found \
                or any(verdict[key] != record[key] for key in ("case_id", "case_digest", "grader_digest")):
            raise Refused("a person's verdict does not belong to one attempt of this study")
        if not is_open(record):
            raise Refused("a person's verdict is recorded for an attempt the checks had settled")
        found[verdict["attempt"]] = verdict["passed"]
    return found


def places(records, attempts):
    """[(arm, the record that counts or None)] for each planned attempt. Attempt n of both arms
    is a pair. A pair that lost an arm to the infrastructure may be run again, once, as attempt
    attempts+n of both arms; nothing else is ever run again."""
    by_seat = {(r["arm"], r["attempt"]): r for r in records}
    if len(by_seat) != len(records):
        raise Refused("an attempt is recorded twice")
    if any(not 1 <= n <= 2 * attempts for _, n in by_seat):
        raise Refused("an attempt number is outside the locked plan")
    found = []
    for n in range(1, attempts + 1):
        again = [(arm, n + attempts) for arm in ARMS]
        use = n
        if any(seat in by_seat for seat in again):
            if not any(by_seat.get((arm, n), {}).get("outcome") == "infrastructure" for arm in ARMS):
                raise Refused("only a pair lost to the infrastructure may be run again")
            use = n + attempts
        found += [(arm, by_seat.get((arm, use))) for arm in ARMS]
    return found


def seats(records, attempts, given=None):
    """({arm: [1, 0 or None per planned attempt]}, attempts never recorded, {arm: how many of
    those verdicts a person gave})."""
    found, unrecorded, by_person = {arm: [] for arm in ARMS}, 0, dict.fromkeys(ARMS, 0)
    for arm, record in places(records, attempts):
        if record is None:
            unrecorded += 1
            found[arm].append(None)
            continue
        passed = given.get(contracts.digest(record)) if given else None
        by_person[arm] += passed is not None and is_open(record)
        found[arm].append(verdict_of(record, passed))
    return found, unrecorded, by_person


def difference(found, fill=None):
    """B's pass fraction less A's. fill: what stands in for a missing verdict in (A, B); without
    it only judged attempts count, and an arm with none gives no difference."""
    rates = []
    for arm, stand_in in zip(ARMS, fill or (None, None)):
        values = [stand_in if v is None else v for v in found[arm]]
        values = [v for v in values if v is not None]
        if not values:
            return None
        rates.append(sum(values) / len(values))
    return rates[1] - rates[0]


# Every missing verdict as bad, then as good, for the change. Any real completion lies between.
WORST, BEST = (1, 0), (0, 1)


# ------------------------------------------------------------ accounting

def percentile(values, share):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else None


def spent(records, successes):
    """Everything every recorded attempt cost, lost and replaced ones too."""
    tokens = {name: sum(r["tokens"][name] for r in records) for name in contracts.TOKENS}
    tools = collections.Counter()
    for r in records:
        tools.update(r["tool_calls"])
    seconds = [r["seconds"] for r in records]
    new = sum(new_tokens(r) for r in records)
    # A sum over only some attempts would read as the total, so it is given for all or not at all.
    observed = {name: sum(r[name] for r in records) if all(name in r for r in records) else None
                for name in ("retries", "wrong_calls")}
    per = {"new_tokens": new, "cache_read_tokens": tokens["cache_read"], "seconds": sum(seconds)}
    return {
        "attempts": len(records), "successes": successes,
        "outcomes": dict(sorted(collections.Counter(r["outcome"] for r in records).items())),
        "seconds": {"total": sum(seconds), "median": statistics.median(seconds) if seconds else None,
                    "p90": percentile(seconds, 0.9)},
        "model_replies": sum(r["model_replies"] for r in records),
        "tool_calls": dict(sorted(tools.items())), "tokens": tokens, **observed,
        "per_success": {name: value / successes if successes else None for name, value in per.items()},
    }


def accounting(cases, by_case, seated, limits):
    arms = {}
    for arm in ARMS:
        records = [r for case_id in cases for r in by_case.get(case_id, ()) if r["arm"] == arm]
        arms[arm] = spent(records, sum(v == 1 for case_id in cases for v in seated[case_id][arm]))
    flags = []
    for name, base in arms["A"]["per_success"].items():
        changed = arms["B"]["per_success"][name]
        if changed is None and arms["B"]["attempts"]:
            flags.append(f"{name}: no success with the change")
        elif base is not None and changed is not None and changed > base * (1 + limits["cost_increase"]) + ZERO:
            flags.append(f"{name} per success is more than {limits['cost_increase']:.0%} higher with the change")
    return {**arms, "flags": flags}


# ------------------------------------------------------------ the lock

def treatment_of(cases):
    """The one change every case of a study makes. Two wordings are two interventions."""
    found = {}
    for case in cases:
        treatment = dict(case["treatment"])
        treatment.pop("file", None)
        if "block" in treatment:
            treatment["block"] = treatment["block"].strip()
        found[contracts.digest(treatment)] = treatment
    if len(found) != 1:
        raise Refused("the cases do not all make the same single change")
    return next(iter(found.values()))


def lock(store, study_id, split, manifests, pilot_study_id="", max_replies=None):
    """Fixes, before the first attempt, the cases, the change, the stopping rule (through the
    roster's study) and what each arm of each case is launched with. manifests: {case_id: {"A":
    digest, "B": digest}} as the runner computes them."""
    roster = store.get("roster", "roster")
    if roster is None:
        raise Refused("there is no roster to lock")
    stored = {name: store.get("input", name) for name in store.names("input")}
    cases = {name: case for name, case in stored.items() if case and case["split"] == split}
    if not cases or set(manifests) != set(cases):
        raise Refused(f"the manifests must name exactly the {len(cases)} frozen {split} cases")
    for given in manifests.values():
        if set(given) != set(ARMS) or not all(isinstance(v, str) and v for v in given.values()) \
                or given["A"] == given["B"]:
            raise Refused("each case needs two different manifest digests, one per arm")
    record = contracts.check({
        "format": "replay-lock/1", "study_id": study_id, "split": split, "pilot_study_id": pilot_study_id,
        "roster_digest": contracts.digest(roster), "treatment": treatment_of(cases.values()),
        "cases": {name: {"case_digest": contracts.digest(case),
                         "grader_digest": contracts.digest(store.get("grader", name)), **manifests[name]}
                  for name, case in sorted(cases.items())},
    })
    name = store.name_for(study_id)
    held = store.get("lock", name)
    if held is not None:
        if held != record:
            raise Refused("this study is already locked differently")
        return record
    if store.trials(study_id):
        raise Refused("a study is locked before its first attempt")
    if split == "test":
        for other in store.names("lock"):
            found = store.get("lock", other)
            if found and found["split"] == "test" and found["roster_digest"] == record["roster_digest"] \
                    and store.trials(found["study_id"]):
                raise Refused("this unseen set was already opened; a new comparison needs a fresh one")
        required, frozen = requirement(store, record, roster["study"]), \
            [case["weight"] for case in cases.values() if case["set"] == "main"]
        if required["why"]:
            raise Refused(required["why"])
        if effective(frozen) < required["families"] - ZERO:
            points = detectable_points(required["variance"], effective(frozen), roster["study"]["limits"])
            raise Refused(f"not enough independent cases: {len(frozen)} main families worth {effective(frozen):.1f},"
                          f" need {required['families']}"
                          + (f"; these can detect {points:.1f} points" if points else ""))
    elif pilot_study_id:
        raise Refused("a pilot has no pilot of its own")
    fits(store, record, roster["study"], max_replies or attempt_limits()["max_replies"])
    store.put("lock", name, record)
    return record


def fits(store, record, study, max_replies):
    """Refuses a plan that cannot finish inside the study's token ceiling, at the larger of the
    past sessions' tokens per attempt and what its pilot used."""
    attempts = study["pilot_attempts" if record["split"] == "development" else "attempts"]
    runs = len(record["cases"]) * attempts * len(ARMS)
    each = study["budget"]["new_tokens"]
    piloted = store.trials(record["pilot_study_id"]) if record["pilot_study_id"] else []
    if piloted:
        each = max(each, math.ceil(sum(map(new_tokens, piloted)) / len(piloted)))
    ceiling = token_ceiling(study, record["split"], max_replies)
    if runs * each > ceiling:
        raise Refused(f"this plan cannot finish: {runs} attempts at {each} new tokens each need {runs * each},"
                      f" over the study's ceiling of {ceiling}")


# How `stopped` names each of one attempt's limits.
LIMIT_STOPS = {"model_replies": "limit:model-replies", "tool_requests": "limit:tool-requests",
               "seconds": "limit:time"}


def limits_hit(records):
    """How many attempts each limit stopped, lost and replaced ones too."""
    stopped = collections.Counter(record.get("stopped") for record in records)
    return {"attempts": len(records), **{name: stopped[why] for name, why in LIMIT_STOPS.items()}}


def requirement(store, record, study):
    """The families the test needs, from the pilot's variance. The pilot may raise the bar above
    the planning prior's, never lower it."""
    planning = study["planning"]
    variance = planning_variance(planning["between_variance"], planning["within_variance"], study["attempts"])
    found = {"variance": variance, "families": families_needed(variance, study["detectable_gain_points"], study["limits"]),
             "pilot_families": 0, "why": None, "pilot_verdicts_from_a_person": 0,
             "pilot_attempts_awaiting_a_person": 0, "pilot_limits_hit": limits_hit([])}
    pilot_id = record["pilot_study_id"]
    pilot = store.get("lock", store.name_for(pilot_id)) if pilot_id else None
    if pilot is None or pilot["split"] != "development" or pilot["roster_digest"] != record["roster_digest"]:
        found["why"] = "the variance was not recalculated: no locked pilot of this roster"
        return found
    if pilot["treatment"] != record["treatment"]:
        raise Refused("the pilot tried a different change")
    rows, ledger = [], store.trials(pilot_id)
    given = verdicts(store, pilot_id, ledger)
    found["pilot_limits_hit"] = limits_hit(ledger)
    for case_id, records in grouped(pilot, ledger).items():
        seated, _, by_person = seats(records, study["pilot_attempts"], given)
        found["pilot_verdicts_from_a_person"] += sum(by_person.values())
        found["pilot_attempts_awaiting_a_person"] += sum(
            r is not None and is_open(r) and contracts.digest(r) not in given
            for _, r in places(records, study["pilot_attempts"]))
        judged = [[v for v in seated[arm] if v is not None] for arm in ARMS]
        if all(len(values) == study["pilot_attempts"] for values in judged):
            rows.append((sum(judged[0]), len(judged[0]), sum(judged[1]), len(judged[1])))
    found["pilot_families"] = len(rows)
    if len(rows) < study["development"]:
        found["why"] = (f"the variance was not recalculated: {len(rows)} of {study['development']} pilot families"
                        " have every attempt judged")
        if found["pilot_attempts_awaiting_a_person"]:
            found["why"] += f"; {found['pilot_attempts_awaiting_a_person']} attempts await a person's verdict"
        return found
    parts = variance_parts(rows)
    piloted = planning_variance(parts["between"], parts["within_a"] + parts["within_b"], study["attempts"])
    found.update(pilot=parts, pilot_standard_deviation=math.sqrt(piloted),
                 variance=max(variance, piloted))
    found["families"] = families_needed(found["variance"], study["detectable_gain_points"], study["limits"])
    return found


def grouped(record, trials):
    """{case_id: its attempts}, refusing any that the lock does not cover exactly."""
    found = collections.defaultdict(list)
    for trial in trials:
        locked = record["cases"].get(trial["case_id"])
        if trial["study_id"] != record["study_id"] or locked is None:
            raise Refused("an attempt belongs to no locked case of this study")
        if any(trial[key] != locked[key] for key in ("case_digest", "grader_digest")):
            raise Refused("an attempt was run on another case or other checks than the locked ones")
        if trial["manifest_digest"] != locked[trial["arm"]]:
            raise Refused("drift: an attempt ran with another manifest than the locked one; separate the versions")
        found[trial["case_id"]].append(trial)
    return found


# ------------------------------------------------------------ the report

def report(store, study_id):
    record = store.get("lock", store.name_for(study_id))
    if record is None:
        raise Refused("no locked study of that name")
    roster = store.get("roster", "roster")
    if roster is None or contracts.digest(roster) != record["roster_digest"]:
        raise Refused("the roster is not the one this study locked")
    study, limits = roster["study"], roster["study"]["limits"]
    if record["split"] != "test":
        raise Refused("a pilot is read through `power`; only the unseen set gets a verdict")
    drawn = {store.name_for(f"case:{m['family']}"): m for m in roster["members"] if m["split"] == "test"}
    weighted = [m["weight"] for m in drawn.values() if m["set"] == "main"]
    if weighted and not math.isclose(math.fsum(weighted), roster["summary"]["weights_stand_for"]):
        raise Refused("the main weights do not add up to the families they stand for")
    cases = {}
    for case_id in record["cases"]:
        case = store.get("input", case_id)
        if case is None or contracts.digest(case) != record["cases"][case_id]["case_digest"]:
            raise Refused("a locked case is gone or changed")
        member = drawn.get(case_id)
        if member is None or (case["set"], case["weight"], case["relevance"]) != \
                (member["set"], member["weight"], member["relevance"]):
            raise Refused("a case does not match its place in the roster")
        cases[case_id] = case
    ledger = store.trials(study_id)
    by_case, given = grouped(record, ledger), verdicts(store, study_id, ledger)
    seated, unrecorded, by_person = {}, 0, dict.fromkeys(ARMS, 0)
    for case_id in sorted(cases):
        seated[case_id], lost, judged = seats(by_case.get(case_id, []), study["attempts"], given)
        unrecorded += lost
        for arm in ARMS:
            by_person[arm] += judged[arm]

    main = [c for c in sorted(cases) if cases[c]["set"] == "main"]
    unrelated = [c for c in sorted(cases) if cases[c]["relevance"] == "unrelated"]

    def read(group, fill=None, weighted=True):
        units = []
        for case_id in group:
            value = difference(seated[case_id], fill)
            if value is not None:
                weight = cases[case_id]["weight"] if weighted else 1.0
                units.append((cases[case_id]["strata"]["allocation"] if weighted else "", weight, value))
        return interval(units, limits, study["seed"])

    counted = [c for c in main if difference(seated[c]) is not None]
    weights = [cases[c]["weight"] for c in counted]
    required = requirement(store, record, study)
    observed, worst, best = read(main), read(main, WORST), read(main, BEST)
    missing = sum(v is None for c in main for arm in ARMS for v in seated[c][arm])

    why = [required["why"]] if required["why"] else []
    if unrecorded:
        why.append(f"incomplete: {unrecorded} planned attempts were never recorded")
    if effective(weights) < required["families"] - ZERO:
        why.append(f"underpowered: {len(counted)} main families worth {effective(weights):.1f}, need"
                   f" {required['families']}")
    if side(worst) != side(best):
        why.append(f"{missing} missing verdicts could change the answer")
    decision = "no claim" if why else side(worst)

    new_violations, violations = [], {arm: collections.Counter() for arm in ARMS}
    for case_id in sorted(cases):
        kinds = {arm: [v if isinstance(v, str) else json.dumps(v, sort_keys=True)
                       for r in by_case.get(case_id, ()) if r["arm"] == arm for v in r["violations"]] for arm in ARMS}
        for arm in ARMS:
            violations[arm].update(kinds[arm])
        new_violations += sorted(set(kinds["B"]) - set(kinds["A"]))

    # Unrelated families are a check for harm, not a sample of a population: each counts once.
    off = {"observed": read(unrelated, weighted=False), "worst": read(unrelated, WORST, weighted=False)}
    floor = unrelated_needed(limits)
    judged_unrelated = sum(difference(seated[c]) is not None for c in unrelated)
    regression = side(off["observed"]) == "harm"
    no_harm = bool(judged_unrelated >= floor and not unrecorded and off["worst"]["low"] is not None
                   and off["worst"]["low"] > -limits["off_target_points"])

    allowance = {"main": accounting(main, by_case, seated, limits),
                 "unrelated": accounting(unrelated, by_case, seated, limits),
                 "all": accounting(sorted(cases), by_case, seated, limits)}
    allowance["not_recorded"] = [label for label, name in (("retries", "retries"), ("wrong calls", "wrong_calls"))
                                 if allowance["all"]["A"][name] is None or allowance["all"]["B"][name] is None]
    allowance["not_recorded"] += ["clarification requests", "queue time"]

    blockers = []
    if decision != "benefit":
        blockers.append(f"no benefit shown ({decision})")
    if new_violations:
        blockers.append(f"{len(new_violations)} new safety violations with the change")
    if regression:
        blockers.append("unrelated work got worse")
    elif not no_harm:
        blockers.append(f"no material harm to unrelated work is not established ({judged_unrelated} families,"
                        f" at least {floor} needed)")
    blockers += allowance["main"]["flags"]

    rates = {arm: [(sum(v == 1 for v in seated[c][arm]), sum(v is not None for v in seated[c][arm])) for c in main]
             for arm in ARMS}
    success = {}
    for arm in ARMS:
        judged = [(cases[c]["weight"], passes / n) for c, (passes, n) in zip(main, rates[arm]) if n]
        differing, pairs = disagreement(rates[arm])
        success[arm] = {
            "rate": 100 * math.fsum(w * r for w, r in judged) / math.fsum(w for w, _ in judged) if judged else None,
            "disagreeing_attempt_pairs": [differing, pairs],
            "families_passing_every_attempt": sum(passes == study["attempts"] for passes, _ in rates[arm]),
        }
    differences = [d for d in (difference(seated[c]) for c in main) if d is not None]

    strata = collections.defaultdict(lambda: {"drawn": 0, "counted": 0})
    projects = {}
    for case_id, member in drawn.items():
        if member["set"] == "main":
            strata[member["stratum"]]["drawn"] += 1
            strata[member["stratum"]]["counted"] += case_id in counted
            projects[case_id] = member["strata"]["project"]
    without = [read([c for c in main if projects[c] != name]) for name in sorted(set(projects.values()))]
    without = [found["estimate"] for found in without if found]

    return {
        "study_id": study_id, "population": study["population"], "judge": "off",
        "decision": decision, "no_claim_because": why,
        "verdicts_from_a_person": {**by_person, "pilot": required["pilot_verdicts_from_a_person"]},
        "pilot_limits_hit": required["pilot_limits_hit"],
        "rollout": {"blockers": blockers, "note": "nothing is ever enabled by this report"},
        "success": {"with_and_without": success, "difference_points": observed,
                    "worst_case": worst, "best_case": best, "missing_verdicts": missing,
                    "families": {"better": sum(d > 0 for d in differences), "same": sum(d == 0 for d in differences),
                                 "worse": sum(d < 0 for d in differences)}},
        "harm": {"violations": {arm: dict(sorted(violations[arm].items())) for arm in ARMS},
                 "new_violations": new_violations, "unrelated": off["observed"],
                 "unrelated_worst_case": off["worst"], "unrelated_regression": regression,
                 "no_material_harm_established": no_harm},
        "allowance": allowance,
        "coverage": {"main_planned": study["main"], "main_drawn": len(weighted), "main_frozen": len(main), "main_counted": len(counted),
                     "required_families": required["families"], "effective_families": effective(weights),
                     "detectable_gain_points": detectable_points(required["variance"], effective(weights), limits),
                     "by_stratum": dict(sorted(strata.items()))},
        "sensitivity": {
            "unweighted": read(main, weighted=False),
            "relevant_only": read([c for c in main if cases[c]["relevance"] == "relevant"]),
            "diagnostic": read([c for c in sorted(cases) if cases[c]["set"] == "diagnostic"], weighted=False),
            "largest_weight_share": max(weights) / sum(weights) if weights else None,
            "estimate_without_one_project": [min(without), max(without)] if without else None,
        },
        "limits_of_this_result": [
            "screened, replayable work in the chosen runtime only",
            "says nothing about live production, human time saved, other models or combined changes",
        ],
    }
