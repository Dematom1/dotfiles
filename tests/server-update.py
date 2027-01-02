"""Bounded check of scripts/server-update.py (the agent server's way back).

The rules, from the ask for "security updates with a way back to the previous
version":
  1. Once an attempt settles, the server runs the new system, which passed every
     check the old one passed, or the system it ran before, and another restart
     boots that same system.
  2. A system that could not boot or did not stay healthy is never installed again.
  3. A system whose hardware file is not filled in is never installed.
  4. A system is held against only once the server has tried to boot it.

The real script runs against a pretend machine (profile, boot menu, firmware
variables) for every kind of new system and every way of cutting the power
before or after any of its commands, up to two cuts per attempt.
"""

import contextlib
import importlib.util
import io
import itertools
import os
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "server-update.py"
spec = importlib.util.spec_from_file_location("server_update", SCRIPT)
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)

KINDS = ("healthy", "unhealthy", "unstable", "unbootable")
MAX_CUTS = 2


class PowerCut(Exception):
    pass


class Reboot(Exception):
    pass


class Machine:
    def __init__(self, root, kind, cuts=(), ready=True, fails=None):
        self.root, self.kind, self.cuts, self.fails = root, kind, set(cuts), fails
        self.old = self.system("old", ready=True)
        self.new = self.system("new", ready=ready)
        self.generations = []
        update.PROFILE = root / "system"
        update.CURRENT = root / "current"
        update.STATE = root / "state"
        update.BOOT_ID = root / "boot_id"
        update.STATE.mkdir()
        self.boots = 0
        self.tried = False
        self.steps = 0
        self.installed = []
        self.pinned = self.oneshot = ""
        self.set_generation(self.old)
        self.menu_default = "nixos-generation-1.conf"
        self.entries = {"nixos-generation-1.conf": self.old}
        self.start(self.old)

    def system(self, name, ready):
        path = self.root / name
        (path / "etc").mkdir(parents=True)
        if ready:
            (path / "etc" / "server-hardware-ready").touch()
        return os.path.realpath(path)

    def set_generation(self, system):
        self.generations.append(system)
        link = self.root / f"system-{len(self.generations)}-link"
        link.symlink_to(system)
        update.PROFILE.unlink(missing_ok=True)
        update.PROFILE.symlink_to(link.name)

    def start(self, system):
        self.boots += 1
        self.checks = 0
        update.BOOT_ID.write_text(f"boot-{self.boots}\n")
        update.CURRENT.unlink(missing_ok=True)
        update.CURRENT.symlink_to(system)

    def boots_into(self):
        return self.entries[self.pinned or self.menu_default]

    def power_cycle(self):
        """The firmware's choice; a system that cannot boot panics and restarts."""
        for _ in range(3):
            entry = self.oneshot or self.pinned or self.menu_default
            self.oneshot = ""
            system = self.entries[entry]
            self.tried = self.tried or system == self.new
            if not (system == self.new and self.kind == "unbootable"):
                self.start(system)
                return
        raise AssertionError("the server never boots again")

    def command(self, *command):
        for point, effect in (("before", False), ("after", True)):
            if effect:
                self.perform(command)
            if (self.steps, point) in self.cuts:
                self.steps += 1
                raise PowerCut
        self.steps += 1
        if command == ("systemctl", "reboot"):
            raise Reboot
        return command[:2] != self.fails

    def perform(self, command):
        if command[:2] == self.fails:
            return
        if command[0] == "nix-env":
            self.set_generation(command[-1])
        elif command[0].endswith("switch-to-configuration"):
            assert command[1] == "boot", command
            entry = update.generation_entry()
            self.entries[entry] = command[0].removesuffix("/bin/switch-to-configuration")
            self.menu_default = entry
            self.installed.append(self.entries[entry])
        elif command[:2] == ("bootctl", "set-default"):
            self.pinned = command[2]
        elif command[:2] == ("bootctl", "set-oneshot"):
            self.oneshot = command[2]
        else:
            assert command == ("systemctl", "reboot"), command

    def check(self):
        if os.path.realpath(update.CURRENT) != self.new:
            return True
        self.checks += 1
        if self.kind == "unstable":
            return self.checks == 1
        return self.kind == "healthy"

    def attempt(self):
        """Apply the new system and follow every restart until nothing is open."""
        first = True
        for _ in range(12):
            try:
                if first:
                    first = False
                    update.apply(self.new)
                pending = update.read_pending()
                if pending:
                    update.judge(pending)
                if not update.read_pending():
                    return
            except (PowerCut, Reboot):
                self.power_cycle()
                continue
            # An attempt left open is settled by the next night's run or boot.
            self.power_cycle()
        raise AssertionError("the attempt never settles")


@contextlib.contextmanager
def machine(**options):
    with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
        pretend = Machine(Path(os.path.realpath(folder)), **options)
        update.run = pretend.command
        update.CHECKS = {"service": pretend.check}
        update.DEADLINE = update.SETTLE = 0
        yield pretend


def holds(pretend, case):
    running = os.path.realpath(update.CURRENT)
    assert update.read_pending() is None, case
    assert running in (pretend.old, pretend.new), case
    if running == pretend.new:
        assert pretend.kind == "healthy", f"kept a bad system: {case}"
    assert pretend.boots_into() == running, f"a restart would change systems: {case}"
    assert os.path.realpath(update.PROFILE) == running, case
    if pretend.new in update.rejected():
        assert pretend.tried, f"rejected a system that never booted: {case}"


def main():
    cases = 0
    for kind in KINDS:
        with machine(kind=kind) as pretend:
            pretend.attempt()
            holds(pretend, kind)
            # The good outcome happens, and a bad system is gone back from.
            running = os.path.realpath(update.CURRENT)
            assert running == (pretend.new if kind == "healthy" else pretend.old), kind
            assert (pretend.new in update.rejected()) == (kind != "healthy"), kind
            points = [(step, point) for step in range(pretend.steps) for point in ("before", "after")]
        # Cuts move later commands, so look past the uninterrupted run's last step.
        points += [(step, point) for step in range(len(points) // 2, 16) for point in ("before", "after")]
        for count in range(1, MAX_CUTS + 1):
            for cuts in itertools.combinations(points, count):
                with machine(kind=kind, cuts=cuts) as pretend:
                    case = f"{kind}, power cut at {cuts}"
                    pretend.attempt()
                    holds(pretend, case)
                    if pretend.new in update.rejected():
                        before = len(pretend.installed)
                        assert update.apply(pretend.new), case
                        assert len(pretend.installed) == before, f"installed again: {case}"
                    cases += 1

    for failing in (("nix-env", "--profile"), ("bootctl", "set-oneshot")):
        with machine(kind="healthy", fails=failing) as pretend:
            assert not update.apply(pretend.new), failing
            assert os.path.realpath(update.CURRENT) == pretend.old, failing
            if failing[0] == "bootctl":
                holds(pretend, failing)
            assert pretend.new not in update.rejected(), "a failed install is not the system's fault"
            cases += 1

    with machine(kind="healthy", ready=False) as pretend:
        assert not update.apply(pretend.new)
        assert not pretend.installed and pretend.steps == 0, "installed an unfilled system"
        cases += 1

    with machine(kind="healthy") as pretend:
        os.environ.update(SERVER_UPDATE_WINDOW="03:00-05:00", SERVER_UPDATE_NOW="12:00")
        try:
            assert update.apply(pretend.new) and pretend.steps == 0, "rebooted outside the window"
        finally:
            del os.environ["SERVER_UPDATE_WINDOW"], os.environ["SERVER_UPDATE_NOW"]
        cases += 1

    print(f"server-update: {cases} cases hold")


if __name__ == "__main__":
    sys.exit(main())
