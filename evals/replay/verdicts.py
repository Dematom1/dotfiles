"""A person's verdict on an attempt the checks left open. The runner keeps what the person needs
to see, encrypted and expiring; the person is shown it under a ticket that says neither which arm
ran nor what became of the task in real life. No model judges anything. The rule for when a
verdict counts is analysis.is_open."""

import difflib
import os
from pathlib import Path
import stat

import analysis
import contracts

FILE_LIMIT = 200_000     # bytes of one file a person is asked to read
SHOWN_LIMIT = 1_000_000  # characters of all changes together


def ticket_of(store, record):
    return store.name_for("ticket:" + ":".join(str(record[k]) for k in ("study_id", "case_id", "arm", "attempt")))


def entry_of(store, record):
    # Study and case in the name, so that purging either takes the entry with it.
    return f"{store.name_for(record['study_id'])}-{record['case_id']}-{ticket_of(store, record)}"


def work_left(after):
    """{path: ("link", target) | ("file", path)} of an attempt's tree, without following a link:
    the agent may have left one that points at the person's own files."""
    found, unread = {}, []
    for folder, folders, files in os.walk(after, onerror=unread.append):
        if Path(folder) == after and ".git" in folders:
            folders.remove(".git")
        for name in files + [n for n in folders if os.path.islink(os.path.join(folder, n))]:
            path = Path(folder) / name
            mode = path.lstat().st_mode
            kind = ("link", os.readlink(path)) if stat.S_ISLNK(mode) else \
                ("file", path) if stat.S_ISREG(mode) else ("other", None)
            found[path.relative_to(after).as_posix()] = kind
    for error in unread:
        found[Path(error.filename).relative_to(after).as_posix()] = ("other", None)
    return found


def change_of(before, now, block):
    """What one path's change reads as, or None when the attempt left it as it was."""
    old = "" if before is None else before["text"]
    was_link = before is not None and before["mode"] == "120000"
    if now is None:
        new = ""
    elif now[0] == "link":
        if was_link and now[1] == old:
            return None
        return f"now a symlink to {now[1]}\n"
    elif now[0] == "other":
        return "now something that cannot be read\n"
    else:
        try:
            size = now[1].stat().st_size
            if size > max(FILE_LIMIT, len(old.encode()) + len(block.encode())):
                return f"{size} bytes, too large to show\n"
            new = now[1].read_bytes().decode()
            runs = bool(now[1].stat().st_mode & 0o111)
        except UnicodeDecodeError:
            return f"{size} bytes of binary content\n"
        except OSError:
            return "now something that cannot be read\n"
        if block:
            new = new.replace(block, "")
    mode = ""
    if before is not None and now is not None and not was_link and runs != (before["mode"] == "100755"):
        mode = "now executable\n" if runs else "no longer executable\n"
    if before is not None and now is not None and new == old and not was_link:
        return mode or None
    if len(new.encode()) > FILE_LIMIT or len(old.encode()) > FILE_LIMIT:
        return mode + "changed, too large to show\n"
    lines = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                 "before" if before is not None else "absent",
                                 "after" if now is not None else "deleted")
    body = "".join(line if line.endswith("\n") else line + "\n" for line in lines)
    return mode + (body or ("empty file added\n" if before is None else "deleted\n"))


def evidence(case, after, graded):
    """What the person is shown of one attempt. The tree is read against arm A's starting files
    with the treated block taken out, so the same work reads the same from either arm."""
    block = case["treatment"].get("block", "")
    start = contracts.arm_files(case, "A")
    left = work_left(Path(after))
    changes, shown = [], 0
    for path in sorted(set(start) | set(left)):
        found = change_of(start.get(path), left.get(path), block)
        if found is None:
            continue
        shown += len(found)
        changes.append({"path": path, "change": found if shown <= SHOWN_LIMIT else "not shown, over the limit\n"})
    points = [str(point).replace(block, "") if block else str(point) for point in graded["review"]]
    if graded.get("broke"):
        points = ["The hidden checks did not finish on this work, so nothing of it is checked."]
    return contracts.check({"format": "replay-evidence/1", "case_id": case["case_id"],
                            "case_digest": contracts.digest(case), "open": points, "changes": changes})


def keep(store, record, case, after, graded):
    """Stores the evidence of an open attempt for as long as its case lives, and returns its digest."""
    found = evidence(case, after, graded)
    store.put("evidence", entry_of(store, record), found, until=store.expiry("input", record["case_id"]))
    return contracts.digest(found)


def counted_open(store, study_id):
    """({ticket: record} of the open attempts that count in the study, the verdicts given)."""
    lock = store.get("lock", store.name_for(study_id))
    roster = store.get("roster", "roster")
    if lock is None or roster is None:
        raise analysis.Refused("no locked study of that name")
    attempts = roster["study"]["pilot_attempts" if lock["split"] == "development" else "attempts"]
    ledger = store.trials(study_id)
    found = {}
    for records in analysis.grouped(lock, ledger).values():
        for _, record in analysis.places(records, attempts):
            if record is not None and analysis.is_open(record):
                found[ticket_of(store, record)] = record
    return found, analysis.verdicts(store, study_id, ledger)


def queue(store, study_id):
    """The tickets awaiting a verdict, in an order that says nothing about case or arm."""
    found, given = counted_open(store, study_id)
    waiting = sorted(ticket for ticket, record in found.items() if contracts.digest(record) not in given)
    return {"awaiting_a_person": waiting, "judged": len(found) - len(waiting)}


def awaiting(store, study_id, ticket):
    """(record, case, evidence) of one ticket that has no verdict yet."""
    found, given = counted_open(store, study_id)
    record = found.get(ticket)
    if record is None:
        raise analysis.Refused("no open attempt of that ticket in this study")
    if contracts.digest(record) in given:
        raise analysis.Refused("this attempt has its verdict; a verdict is given once")
    case = store.get("input", record["case_id"])
    kept = store.get("evidence", entry_of(store, record))
    if case is None or kept is None:
        raise analysis.Refused("what there was to judge has expired or was purged")
    if contracts.digest(case) != record["case_digest"] or contracts.digest(kept) != record.get("evidence"):
        raise analysis.Refused("the case or the kept work is not the one this attempt recorded")
    return record, case, kept


def printable(text):
    """The agent wrote some of this: nothing in it may drive the terminal it is read in."""
    return "".join(c if c in "\n\t" or c.isprintable() else repr(c)[1:-1] for c in text)


def show(store, study_id, ticket):
    _, case, kept = awaiting(store, study_id, ticket)
    parts = [f"Ticket {ticket}", "", "Request:", case["request"]]
    if case["prior_decisions"]:
        parts += ["", "Already decided:", *(f"- {d}" for d in case["prior_decisions"])]
    parts += ["", "The checks could not settle:", *(f"- {point}" for point in kept["open"])]
    parts += ["", "What the work changed:" if kept["changes"] else "The work changed no file."]
    for change in kept["changes"]:
        parts += [f"===== {change['path']}", change["change"].rstrip("\n")]
    return printable("\n".join(parts))


def give(store, study_id, ticket, passed, reviewer):
    """Records a person's verdict, once, on the attempt the ticket stands for."""
    if not reviewer.strip():
        raise analysis.Refused("a verdict names who gave it: --reviewer")
    record, _, _ = awaiting(store, study_id, ticket)
    first = f"{store.name_for(study_id)}-000000"
    store.put("verdict", entry_of(store, record), contracts.check({
        "format": "replay-verdict/1", "study_id": study_id, "attempt": contracts.digest(record),
        "case_id": record["case_id"], "case_digest": record["case_digest"],
        "grader_digest": record["grader_digest"], "passed": passed, "reviewer": reviewer.strip()}),
        until=store.expiry("trial", first))
