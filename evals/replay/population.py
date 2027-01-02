"""Coverage counts, families of related tasks, and the seeded draw. Everything is decided from
what was known when a task was asked, except the outcome, which is only counted."""

import collections
import datetime
import hashlib
import re

import analysis
import contracts
import privacy
import reader

SHINGLE = 5
SAME = 0.6        # requests this alike are one family
AMBIGUOUS = 0.35  # from here up to SAME a person decides, or both families are left out
# Wording found in more requests than this is a template's, not the task's. Compared as the task's
# own, it made a quarter of a million doubtful pairs out of 2,000 real requests.
COMMON = 20
# The one task link that means the same work. Following the others, or every task key a request
# names, chains unrelated tasks: thousands of real ones became a single family.
SAME_WORK = {"replaced-by"}
SMALL = 5         # a stratum with fewer families is collapsed before drawing
SHARED_BRANCHES = {None, "", "main", "master"}


def load(tasks, root, since=None, until=None):
    """The tasks started in the window and every session log each one has."""
    chosen = {task_id: task for task_id, task in tasks.items()
              if (since is None or task["created_at"] >= since) and (until is None or task["created_at"] < until)}
    sessions = {task_id: [reader.read_session(path, task_id) for path in reader.session_files(root, task_id)]
                for task_id in chosen}
    return chosen, sessions


def opening(members, sessions):
    """A family's first task that was ever worked on, with its first session: one never started
    has no request to replay and no answer to leak."""
    for task_id in members:
        first = episode(sessions[task_id])
        if first:
            return task_id, first
    return members[0], None


def episode(sessions):
    """The first session with a request: the one that started before any answer existed."""
    asked = [s for s in sessions if s.request]
    return min(asked, key=lambda s: (s.first_at, s.conversation)) if asked else None


def screen(session):
    """Why a session cannot seed a replay, or None. Abandoned, failed, answer-only and
    no-tool work passes: success is not asked."""
    if session is None:
        return "no-request"
    # A record too long or unreadable to screen is why its call then looks unanswered.
    causes = ("oversize-record", "unreadable-record")
    return min(session.problems, key=lambda p: (p not in causes, p)) if session.problems else None


def census(tasks, sessions, registered=None):
    stages = ("logs", "id_matched", "has_turns", "finished_clean_answered", "with_tool_pair")
    counts = {stage: [0, set()] for stage in stages}
    problems = collections.Counter()
    for task_id, logs in sessions.items():
        for log in logs:
            matched = "session-id-mismatch" not in log.problems
            turns = matched and log.has_user and log.has_assistant and log.has_model
            clean = turns and tasks[task_id]["status"] == "done" and log.end_text and not (
                log.problems & {"oversize-record", "unreadable-record"})
            for stage, passed in zip(stages, (True, matched, turns, clean, clean and log.pairs > 0)):
                if passed:
                    counts[stage][0] += 1
                    counts[stage][1].add(task_id)
            problems.update(log.problems)
    episodes = {task_id: episode(logs) for task_id, logs in sessions.items()}
    rejects = collections.Counter(filter(None, (screen(log) for log in episodes.values())))
    report = {
        "tasks": len(tasks),
        "tasks_without_logs": sum(not logs for logs in sessions.values()),
        "stages": {stage: {"sessions": n, "tasks": len(ids)} for stage, (n, ids) in counts.items()},
        "session_problems": dict(sorted(problems.items())),
        "tasks_eligible": len(tasks) - sum(rejects.values()),
        "tasks_rejected": dict(sorted(rejects.items())),
    }
    if registered is not None:
        report["unregistered_logs"] = sum(
            log.conversation not in registered.get(task_id, ()) for task_id, logs in sessions.items() for log in logs)
    return report


class Union:
    def __init__(self, ids):
        self.up = {i: i for i in ids}

    def root(self, item):
        while self.up[item] != item:
            self.up[item] = self.up[self.up[item]]
            item = self.up[item]
        return item

    def join(self, a, b):
        # Either end may be a task outside the window: two tasks it ties are still one family.
        for item in (a, b):
            self.up.setdefault(item, item)
        a, b = self.root(a), self.root(b)
        self.up[max(a, b)] = min(a, b)


def paired(resolutions, tasks):
    """{frozenset of two task ids: call}. A typing slip must not quietly read as "different"."""
    calls = {}
    for pair, call in resolutions.items():
        ids = frozenset(pair.split())
        if len(ids) != 2 or ids - set(tasks) or call not in ("same", "different") \
                or calls.get(ids, call) != call:
            raise reader.Refused(f"resolution {pair!r}: needs two task ids from the export and \"same\" or \"different\"")
        calls[ids] = call
    return calls


def families(tasks, sessions, links=(), resolutions=None):
    """({family key: [task ids, oldest first]}, {family keys left out as ambiguous},
    {(family, family)} that refer to each other without being one piece of work).
    resolutions: {"<task id> <task id>": "same" or "different"}, the person's calls."""
    resolutions = paired(resolutions or {}, tasks)
    union = Union(tasks)
    keys = {task["key"]: task_id for task_id, task in tasks.items() if task.get("key")}
    branches, issues, texts, grams = {}, {}, {}, {}
    refers = []
    for task_id, task in tasks.items():
        if task.get("parent_id"):
            union.join(task_id, task["parent_id"])
        if task.get("branch") not in SHARED_BRANCHES:
            where = (task.get("project_key"), task["branch"])
            union.join(task_id, branches.setdefault(where, task_id))
        first = episode(sessions[task_id])
        request = first.request if first else ""
        for key in re.findall(r"\b[A-Z][A-Z0-9]{1,7}-\d+\b", request):
            if key in keys:
                refers.append((task_id, keys[key]))
        for number in re.findall(r"(?<![\w&])#(\d+)\b", request):
            union.join(task_id, issues.setdefault((task.get("project_key"), number), task_id))
        said = " ".join(privacy.words(request))
        if said:
            union.join(task_id, texts.setdefault(said, task_id))
        grams[task_id] = privacy.shingles(request, SHINGLE)
    for a, b, kind in links:
        if kind in SAME_WORK:
            union.join(a, b)
        else:
            refers.append((a, b))

    seen = collections.Counter(gram for own in grams.values() for gram in own)
    distinct = {task_id: {g for g in own if seen[g] <= COMMON} for task_id, own in grams.items()}
    index, unsure = collections.defaultdict(list), []
    for task_id in sorted(tasks):
        shared = collections.Counter(other for gram in grams[task_id] for other in index[gram])
        for other, n in shared.items():
            call = resolutions.get(frozenset((task_id, other)))
            if call is not None:
                continue
            # All the wording decides what is the same: a template sent again and again with a new
            # date is one piece of work. Only doubt ignores what many requests share.
            alike = n / (len(grams[task_id]) + len(grams[other]) - n)
            own, theirs = distinct[task_id], distinct[other]
            trimmed = len(own & theirs) / len(own | theirs) if own & theirs else 0
            if alike >= SAME or trimmed >= SAME:
                union.join(task_id, other)
            elif trimmed >= AMBIGUOUS:
                unsure.append((task_id, other))
        for gram in grams[task_id]:
            index[gram].append(task_id)
    for pair, call in resolutions.items():
        if call == "same":
            union.join(*pair)

    groups = collections.defaultdict(list)
    for task_id in tasks:
        groups[union.root(task_id)].append(task_id)
    for members in groups.values():
        members.sort(key=lambda i: (tasks[i]["created_at"], i))
    ambiguous = {union.root(i) for a, b in unsure if union.root(a) != union.root(b) for i in (a, b)}
    references = {(union.root(a), union.root(b)) for a, b in refers
                  if a in union.up and b in union.up and union.root(a) != union.root(b)}
    return dict(groups), ambiguous, references


def strata_of(task, session):
    """What selection is tracked by. Unknown values stay visible."""
    length = len(privacy.words(session.request)) if session else 0
    week = datetime.datetime.fromtimestamp(task["created_at"] / 1000, datetime.timezone.utc).isocalendar()
    return {
        "week": f"{week.year}-{week.week:02d}",
        "project": task.get("project_key") or "unknown",
        "type": task.get("kind") or "unknown",
        "model": task.get("model") or "unknown",
        "difficulty": "unknown" if not length else "short" if length < 40 else "medium" if length < 120 else "long",
        "outcome": task.get("closed_reason") or task.get("status") or "unknown",
    }


def order(seed, key):
    return hashlib.sha256(f"{seed}\0{key}".encode()).hexdigest()


def collapse(pool, size):
    """{family: stratum label}: project and difficulty, then difficulty alone, then one rest.
    Every stratum ends large enough to draw from: one with no draw would drop out of the weights."""
    labels = {key: (s["project"], s["difficulty"]) for key, s in pool.items()}
    for coarser in (lambda label: ("other", label[1]), lambda label: ("other", "other")):
        sizes = collections.Counter(labels.values())
        labels = {key: coarser(label) if sizes[label] < SMALL else label for key, label in labels.items()}
    while len(sizes := collections.Counter(labels.values())) > 1 and min(sizes.values()) * size < len(pool):
        smallest = sorted(sizes, key=lambda label: (sizes[label], label))[:2]
        labels = {key: ("other", "other") if label in smallest else label for key, label in labels.items()}
    return {key: "/".join(label) for key, label in labels.items()}


def draw(pool, size, seed):
    """Proportional allocation by largest remainder: ([(family, stratum, weight)], reserve order)."""
    size = min(size, len(pool))
    labels = collapse(pool, size)
    groups = collections.defaultdict(list)
    for key in sorted(pool, key=lambda key: order(seed, key)):
        groups[labels[key]].append(key)
    shares = {label: size * len(keys) / len(pool) for label, keys in groups.items()} if pool else {}
    quota = {label: int(share) for label, share in shares.items()}
    for label in sorted(shares, key=lambda label: (quota[label] - shares[label], order(seed, label)))[:size - sum(quota.values())]:
        quota[label] += 1
    chosen = [(key, label, len(keys) / quota[label]) for label, keys in sorted(groups.items())
              for key in keys[:quota[label]]]
    reserve = {label: keys[quota[label]:] for label, keys in sorted(groups.items())}
    return chosen, reserve


def to_label(tasks, sessions, seed, links=(), resolutions=None, labels=None, since=None, until=None):
    """[(task id, request)] of the families still without a relevance label, in the seeded order
    the draw takes them. Nothing of what became of them is given."""
    groups, ambiguous, _ = families(tasks, sessions, links, resolutions)
    found = []
    for family in sorted(groups, key=lambda family: order(seed, family)):
        task_id, first = opening(groups[family], sessions)
        started = tasks[groups[family][0]]["created_at"]
        if task_id in (labels or {}) or family in ambiguous or screen(first) \
                or (since is not None and started < since) or (until is not None and started >= until):
            continue
        found.append((task_id, first.request))
    return found


def sample(tasks, sessions, study, links=(), resolutions=None, labels=None, development=(),
           since=None, until=None):
    """The roster. tasks: the whole export, so relatives link across dates; since and until pick the
    families whose first task was started inside them. labels: {task id: relevance}, set before any
    outcome is seen. development: task ids already inspected, whose families can only be development."""
    labels = labels or {}
    unknown = sorted(set(development) - set(tasks))
    if unknown:
        raise reader.Refused(f"development names tasks that are not in the export: {unknown}")
    groups, ambiguous, references = families(tasks, sessions, links, resolutions)
    frame, excluded, strata, relevance, opened = {}, collections.Counter(), {}, {}, {}
    inspected = {family for family, members in groups.items() if set(members) & set(development)}
    for family, members in groups.items():
        opened[family], first = opening(members, sessions)
        strata[family] = strata_of(tasks[opened[family]], first)
        relevance[family] = labels.get(opened[family], "unknown")
        if family in inspected:
            continue
        started = tasks[members[0]]["created_at"]
        if (since is not None and started < since) or (until is not None and started >= until):
            why = "outside-window"
        else:
            why = "ambiguous-link" if family in ambiguous else screen(first)
        if why:
            excluded[why] += 1
        else:
            frame[family] = strata[family]
    episodes = set(opened.values())
    for task_id, label in labels.items():
        if task_id not in episodes or label not in ("relevant", "unrelated"):
            raise reader.Refused(f"label for {task_id!r}: only a family's episode takes \"relevant\" or \"unrelated\"")

    seed = study["seed"]
    size = study["development"]
    # Development covers both kinds of work where the labels allow it.
    picked = sorted((f for f in frame if relevance[f] == "unrelated"), key=lambda f: order(seed, f))[:size // 2]
    picked += sorted((f for f in frame if relevance[f] == "relevant"), key=lambda f: order(seed, f))[:size - len(picked)]
    picked += sorted((f for f in frame if f not in picked), key=lambda f: order(seed, f))[:size - len(picked)]
    # A test family that refers to tuned work, or is referred to by it, would not be unseen.
    tuned = set(picked) | inspected
    tied = {b for a, b in references if a in tuned} | {a for a, b in references if b in tuned}
    barred = tied & set(frame) - tuned
    if barred:
        excluded["refers-to-development"] = len(barred)
    frame = {f: s for f, s in frame.items() if f not in barred}
    rest = {f: s for f, s in frame.items() if f not in tuned}

    primary = rest if study["population"] == "mix" else {f: s for f, s in rest.items() if relevance[f] == "relevant"}
    main, reserve = draw(primary, study["main"], seed)
    taken = {family for family, _, _ in main}
    wanted = study["diagnostic"]
    unrelated_in_main = sum(relevance[f] == "unrelated" for f in taken)
    left = sorted((f for f in rest if f not in taken), key=lambda f: order(seed, f))
    diagnostic = [f for f in left if relevance[f] == "unrelated"][:max(0, min(wanted, wanted - unrelated_in_main))]
    diagnostic += [f for f in left if relevance[f] == "relevant"][:wanted - len(diagnostic)]

    members = []
    for family in sorted(set(picked) | inspected):
        members.append({"family": family, "split": "development", "set": "development", "stratum": None, "weight": None})
    members += [{"family": f, "split": "test", "set": "main", "stratum": label, "weight": weight}
                for f, label, weight in main]
    members += [{"family": f, "split": "test", "set": "diagnostic", "stratum": None, "weight": None}
                for f in diagnostic]
    for member in members:
        family = member["family"]
        member.update(tasks=groups[family], keys=[tasks[i]["key"] for i in groups[family] if tasks[i].get("key")],
                      episode=opened[family], relevance=relevance[family], strata=strata[family])

    shortfalls = [
        f"not enough independent cases: {name} has {have} of {need}"
        for name, have, need in (("development", len(picked), size), ("main", len(main), study["main"]),
                                 ("diagnostic", len(diagnostic), wanted)) if have < need]
    unrelated = sum(relevance[m["family"]] == "unrelated" for m in members if m["split"] == "test")
    needed = analysis.unrelated_needed(study["limits"]) if "limits" in study else 0
    if unrelated < needed:
        shortfalls.append(f"not enough independent cases: unrelated has {unrelated} of {needed}")
    unlabelled = sum(relevance[f] == "unknown" for f in frame)
    if unlabelled:
        shortfalls.append(f"relevance is unlabelled for {unlabelled} families, so they cannot be diagnostic"
                          " or enter a relevant-only sample")

    def tally(keys):
        return {name: dict(sorted(collections.Counter(strata[k][name] for k in keys).items()))
                for name in ("week", "project", "type", "model", "difficulty", "outcome")}

    roster = {
        "study": study, "members": members, "reserve": reserve,
        "summary": {
            "tasks": len(tasks), "families": len(groups), "largest_family": max(map(len, groups.values()), default=0),
            "excluded_families": dict(sorted(excluded.items())), "eligible_families": len(frame),
            "development": len(picked), "inspected": len(inspected), "main": len(main),
            # What the main weights add up to.
            "weights_stand_for": len(primary),
            "diagnostic": len(diagnostic), "shortfalls": shortfalls,
            "mix_before": tally(groups), "mix_eligible": tally(frame),
        },
    }
    roster["test_seal"] = contracts.digest(sorted(
        (m["family"], m["set"]) for m in members if m["split"] == "test"))
    return roster
