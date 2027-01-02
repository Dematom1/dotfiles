#!/usr/bin/env python3
"""Compile private replay cases from this computer's own agent work and report studies of them.
See README.md.

Every command runs inside the macOS sandbox with no network and with nothing writable but the
store and the terminal, so nothing it reads can leave and no source can be changed.
"""

import argparse
import datetime
import getpass
import json
import os
from pathlib import Path
import socket
import stat
import sys
import tempfile
import tomllib

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analysis  # noqa: E402
import contracts  # noqa: E402
import freeze  # noqa: E402
import population  # noqa: E402
import reader  # noqa: E402
import store as stores  # noqa: E402
import verdicts  # noqa: E402

SESSIONS = Path.home() / "Library" / "Application Support" / "infinitary" / "crewmates"
INSIDE = "REPLAY_SANDBOXED"


def quoted(path):
    return json.dumps(os.path.realpath(path))


def sandbox(writable):
    """Replaces this process with itself under the sandbox."""
    allowed = " ".join(f"(subpath {quoted(path)})" for path in writable)
    profile = ("(version 1)(allow default)(deny network*)(deny file-write*)"
               f'(allow file-write* (subpath "/dev") {allowed})')
    os.environ[INSIDE] = "1"
    os.execv("/usr/bin/sandbox-exec",
             ["sandbox-exec", "-p", profile, sys.executable, "-B", str(Path(__file__).resolve()), *sys.argv[1:]])


def require_no_network():
    try:
        with socket.socket() as probe:
            probe.connect(("127.0.0.1", 9))
    except PermissionError:
        return
    except OSError:
        pass
    sys.exit("refusing to run: the network is reachable")


def passphrase(args):
    if not args.key_file:
        return getpass.getpass("Replay store passphrase: ")
    info = args.key_file.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        sys.exit("the key file must belong to you alone (mode 600)")
    if args.key_file.resolve().is_relative_to(args.store.resolve()):
        sys.exit("a key kept inside the store protects nothing")
    return args.key_file.read_text().strip()


def day(text):
    return int(datetime.datetime.fromisoformat(text).timestamp() * 1000)


def inputs(args):
    tasks = reader.read_tasks(args.tasks)
    return population.load(tasks, args.sessions, args.since and day(args.since), args.until and day(args.until))


def optional(path, default):
    return json.loads(path.read_text()) if path else default


def command_census(args):
    tasks, sessions = inputs(args)
    registered = optional(args.register, None)
    print(json.dumps(population.census(tasks, sessions, registered), indent=2))


def command_sample(args):
    # Every task is read: families are formed across dates, and the window picks among them.
    tasks, sessions = population.load(reader.read_tasks(args.tasks), args.sessions)
    study = tomllib.loads(args.study.read_text())
    roster = population.sample(
        tasks, sessions, study, links=reader.read_links(args.links) if args.links else (),
        resolutions=optional(args.resolutions, {}), labels=optional(args.labels, {}),
        development=args.development, since=args.since and day(args.since), until=args.until and day(args.until))
    if not args.dry_run:
        stores.Store(args.store, passphrase(args)).put_roster(roster)
    print(json.dumps({**roster["summary"], "test_seal": roster["test_seal"], "stored": not args.dry_run,
                      "roster_digest": contracts.digest(roster)}, indent=2))


def command_requests(args):
    tasks, sessions = population.load(reader.read_tasks(args.tasks), args.sessions)
    study = tomllib.loads(args.study.read_text())
    found = population.to_label(
        tasks, sessions, study["seed"], links=reader.read_links(args.links) if args.links else (),
        resolutions=optional(args.resolutions, {}), labels=optional(args.labels, {}),
        since=args.since and day(args.since), until=args.until and day(args.until))
    for task_id, request in found:
        print(json.dumps({"task_id": task_id, "request": request}))


def command_verdicts(args):
    print(json.dumps(verdicts.queue(stores.Store(args.store, passphrase(args)), args.study_id), indent=2))


def command_judge(args):
    vault = stores.Store(args.store, passphrase(args))
    if args.verdict is None:
        print(verdicts.show(vault, args.study_id, args.ticket))
        return
    verdicts.give(vault, args.study_id, args.ticket, args.verdict == "pass", args.reviewer)
    print("verdict recorded")


def builder(args, vault):
    binding = json.loads(args.binding.read_text())
    return lambda: freeze.build(args.definition, binding, json.loads(args.register.read_text()), args.sessions,
                                args.repo, vault.get("roster", "roster"), vault)


def command_show(args):
    """Everything a review has to read, and the digests it answers for."""
    vault = stores.Store(args.store, passphrase(args))
    candidate = builder(args, vault)()
    case = candidate["case"]
    for entry in case["files"]:
        print(f"===== {entry['path']} ({entry['mode']})\n{entry['text']}")
    for name in ("request", "prior_decisions", "environment", "treatment"):
        print(f"===== {name}\n{json.dumps(case[name], indent=2)}")
    for entry in candidate["grader"]["files"]:
        print(f"===== grader: {entry['path']}\n{entry['text']}")
    print(json.dumps(freeze.digests(candidate), indent=2))


def command_approve(args):
    vault = stores.Store(args.store, passphrase(args))
    candidate = builder(args, vault)()
    found = freeze.digests(candidate)
    if (found["case_digest"], found["grader_digest"]) != (args.case_digest, args.grader_digest):
        sys.exit("those digests are not what these inputs build; read `show` again")
    freeze.approve(vault, candidate, args.reviewer)
    print("review recorded")


def command_export(args):
    vault = stores.Store(args.store, passphrase(args))
    print(json.dumps(freeze.export(vault, builder(args, vault)), indent=2))


def command_grade(args):
    definition = freeze.definition_of(args.definition)
    files = [{"path": name, "text": (args.definition / name).read_text()} for name in definition["grader"]["files"]]
    result = freeze.grade(files, args.before, args.after)
    print(json.dumps(result, indent=2))
    sys.exit(0 if all(result["checks"].values()) and not result["review"] else 1)


def command_plan(args):
    print(json.dumps(analysis.budget(tomllib.loads(args.study.read_text())), indent=2))


def command_lock(args):
    vault = stores.Store(args.store, passphrase(args))
    record = analysis.lock(vault, args.study_id, args.split, json.loads(args.manifests.read_text()), args.pilot)
    print(json.dumps({"study_id": args.study_id, "cases": len(record["cases"]),
                      "lock_digest": contracts.digest(record)}, indent=2))


def command_power(args):
    vault = stores.Store(args.store, passphrase(args))
    roster = vault.get("roster", "roster")
    pilot = vault.get("lock", vault.name_for(args.study_id))
    if roster is None or pilot is None or pilot["split"] != "development":
        sys.exit("no locked pilot of that name")
    found = analysis.requirement(vault, {**pilot, "pilot_study_id": args.study_id}, roster["study"])
    spent = analysis.spent(vault.trials(args.study_id), 0)
    del spent["successes"], spent["per_success"]
    print(json.dumps({**found, "pilot_spent": spent}, indent=2))


def command_report(args):
    vault = stores.Store(args.store, passphrase(args))
    print(json.dumps(analysis.report(vault, args.study_id), indent=2))


def command_purge(args):
    removed = stores.purge(args.store, everything=args.all, name=args.case)
    print(f"{removed} entries removed")


def parser():
    top = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    top.add_argument("--store", type=Path, default=stores.DEFAULT_ROOT)
    top.add_argument("--key-file", type=Path, help="instead of typing the passphrase")
    commands = top.add_subparsers(dest="command", required=True)

    def add(name, run, help):
        command = commands.add_parser(name, help=help)
        command.set_defaults(run=run)
        return command

    for name, run, help in (("census", command_census, "count what can be replayed; writes nothing"),
                            ("sample", command_sample, "group, split and draw the roster"),
                            ("requests", command_requests, "print the requests still to label; writes nothing")):
        command = add(name, run, help)
        command.add_argument("--tasks", type=Path, required=True)
        command.add_argument("--sessions", type=Path, default=SESSIONS)
        command.add_argument("--since")
        command.add_argument("--until")
        if name == "census":
            command.add_argument("--register", type=Path)
        else:
            command.add_argument("--study", type=Path, default=HERE / "study.toml")
            command.add_argument("--links", type=Path)
            command.add_argument("--labels", type=Path)
            command.add_argument("--resolutions", type=Path)
        if name == "sample":
            command.add_argument("--development", action="append", default=[], metavar="TASK_ID")
            command.add_argument("--dry-run", action="store_true")
    for name, run, help in (("show", command_show, "print a candidate case for review"),
                            ("approve", command_approve, "record that you reviewed it"),
                            ("export", command_export, "freeze a reviewed case into the store")):
        command = add(name, run, help)
        command.add_argument("definition", type=Path)
        command.add_argument("--binding", type=Path, required=True)
        command.add_argument("--register", type=Path, required=True)
        command.add_argument("--sessions", type=Path, default=SESSIONS)
        command.add_argument("--repo", type=Path, default=HERE.parent.parent)
        if name == "approve":
            command.add_argument("--case-digest", required=True)
            command.add_argument("--grader-digest", required=True)
            command.add_argument("--reviewer", required=True)
    command = add("grade", command_grade, "run a definition's checks over two trees")
    command.add_argument("definition", type=Path)
    command.add_argument("before", type=Path)
    command.add_argument("after", type=Path)
    command = add("plan", command_plan, "runs, tokens and families of a study; reads no store")
    command.add_argument("--study", type=Path, default=HERE / "study.toml")
    command = add("lock", command_lock, "fix a study's cases and manifests before its first attempt")
    command.add_argument("study_id")
    command.add_argument("--split", choices=contracts.SPLITS, required=True)
    command.add_argument("--manifests", type=Path, required=True)
    command.add_argument("--pilot", default="", metavar="STUDY_ID", help="the pilot a test study was sized from")
    for name, run, help in (("power", command_power, "the families a pilot says the test needs"),
                            ("report", command_report, "quality, harm and allowance of a finished study")):
        add(name, run, help).add_argument("study_id")
    add("verdicts", command_verdicts, "the attempts that await a person's verdict").add_argument("study_id")
    command = add("judge", command_judge, "show one open attempt, or record your verdict on it")
    command.add_argument("study_id")
    command.add_argument("ticket")
    command.add_argument("--verdict", choices=("pass", "fail"))
    command.add_argument("--reviewer", default="", help="who gives the verdict; needed with --verdict")
    command = add("purge", command_purge, "delete expired entries, one case, or everything")
    command.add_argument("--case")
    command.add_argument("--all", action="store_true")
    return top


def main():
    args = parser().parse_args()
    if not os.environ.get(INSIDE):
        # Grading lays its hidden checks out in a temporary folder; a census writes nothing.
        writable = {"census": [], "requests": [], "plan": [], "grade": [tempfile.gettempdir()]}
        sandbox(writable.get(args.command, [args.store]))
    require_no_network()
    try:
        args.run(args)
    except (freeze.Blocked, stores.Refused, reader.Refused, contracts.Invalid, analysis.Refused) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
