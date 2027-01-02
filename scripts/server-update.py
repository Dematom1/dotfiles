"""Install a new NixOS system and go back if it is unhealthy.

Every update is tried with one boot. The firmware's default stays pinned to the
running system until the new one has booted and passed every check the old one
passed, so a system that cannot boot is left behind by the next power cycle. A
change that never touched the kernel can still stop a boot (a disk layout, a
unit the boot waits for), which is why nothing is switched in place.

State, under SERVER_UPDATE_STATE:
  pending   the attempt in progress, written before anything changes
  rejected  systems gone back from, one per line, never installed again
"""

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ENV = os.environ
PROFILE = Path(ENV.get("SERVER_UPDATE_PROFILE", "/nix/var/nix/profiles/system"))
CURRENT = Path(ENV.get("SERVER_UPDATE_CURRENT", "/run/current-system"))
STATE = Path(ENV.get("SERVER_UPDATE_STATE", "/var/lib/server-update"))
BOOT_ID = Path(ENV.get("SERVER_UPDATE_BOOT_ID", "/proc/sys/kernel/random/boot_id"))
USER = ENV.get("SERVER_UPDATE_USER", "captain")
# How long a new system has to pass the checks, and how long it must keep them.
DEADLINE = float(ENV.get("SERVER_UPDATE_DEADLINE", "180"))
SETTLE = float(ENV.get("SERVER_UPDATE_SETTLE", "60"))

RUN_UNIT = "com.getinfinitary.infinitary.run.service"
WORK_UNIT = "com.getinfinitary.infinitary.work.service"
PORT = 47623


def log(message):
    print(f"server-update: {message}", flush=True)


def run(*command):
    return subprocess.run(command).returncode == 0


def quiet(*command):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", "")


def active(unit):
    return quiet("systemctl", "is-active", unit).returncode == 0


def user_active(unit):
    return quiet("systemctl", "--user", "-M", f"{USER}@", "is-active", unit).returncode == 0


def infinitary_healthy():
    """The first mate's home with its port open, or the service that takes work."""
    if user_active(RUN_UNIT):
        return f":{PORT} " in quiet("ss", "-Hltn").stdout
    return user_active(WORK_UNIT)


CHECKS = {
    "ssh": lambda: active("sshd.service"),
    "tailscale": lambda: active("tailscaled.service"),
    "docker": lambda: quiet("docker", "info").returncode == 0,
    "network": lambda: quiet(
        "curl", "-fsS", "-m", "20", "-o", "/dev/null", "https://cache.nixos.org/nix-cache-info"
    ).returncode == 0,
    "infinitary": infinitary_healthy,
}


def passing():
    return [name for name, check in CHECKS.items() if check()]


def healthy(required):
    """Whether every check that passed before the update passes again and stays."""
    end = time.monotonic() + DEADLINE
    while True:
        failing = [name for name in required if not CHECKS[name]()]
        if not failing:
            break
        if time.monotonic() >= end:
            log(f"failing: {', '.join(failing)}")
            return False
        time.sleep(2)
    time.sleep(SETTLE)
    failing = [name for name in required if not CHECKS[name]()]
    if failing:
        log(f"did not stay healthy: {', '.join(failing)}")
    return not failing


def real(path):
    return os.path.realpath(path)


def read_pending():
    try:
        return json.loads((STATE / "pending").read_text())
    except FileNotFoundError:
        return None


def write_durably(path, text):
    partial = path.with_name(path.name + ".partial")
    with open(partial, "w") as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    os.replace(partial, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def rejected():
    try:
        return (STATE / "rejected").read_text().split()
    except FileNotFoundError:
        return []


def reject(system):
    if system not in rejected():
        write_durably(STATE / "rejected", "".join(f"{s}\n" for s in [*rejected(), system]))


def set_profile(system):
    return run("nix-env", "--profile", str(PROFILE), "--set", system)


def install_boot_entry(system):
    return run(f"{system}/bin/switch-to-configuration", "boot")


def pin_default(entry):
    """Override the boot menu's default; an empty entry removes the override."""
    return run("bootctl", "set-default", entry)


def generation_entry():
    # The profile links to system-<n>-link, and NixOS names its boot entry after n.
    number = os.readlink(PROFILE).split("-")[-2]
    return f"nixos-generation-{number}.conf"


def in_window():
    window = ENV.get("SERVER_UPDATE_WINDOW", "")
    if not window:
        return True
    start, end = window.split("-")
    now = ENV.get("SERVER_UPDATE_NOW") or datetime.now().strftime("%H:%M")
    return start <= now < end


def restore(previous):
    """Make the previous system the installed one again and close the attempt."""
    # The pin comes off only once the boot menu's own default is the old system.
    if not (set_profile(previous) and install_boot_entry(previous) and pin_default("")):
        # pending stays, so the next run finishes restoring.
        log("could not restore the previous system")
        return False
    (STATE / "pending").unlink()
    return True


def judge(pending):
    """Settle the attempt that is open, after its reboot or an interruption."""
    new, previous = pending["new"], pending["previous"]
    if pending["boot_id"] == BOOT_ID.read_text().strip():
        log("the last attempt was interrupted before its reboot; undoing it")
        return restore(previous)
    running = real(CURRENT)
    if running == new:
        if healthy(pending["checks"]):
            if not pin_default(""):
                return False
            (STATE / "pending").unlink()
            log(f"keeping {new}")
            return True
        log(f"going back from {new} to {previous}")
        reject(new)
        return restore(previous) and run("systemctl", "reboot")
    if running == previous and pending["armed"]:
        log(f"{new} did not come up; staying on {previous}")
        reject(new)
    return restore(previous)


def apply(new):
    new = real(new)
    pending = read_pending()
    if pending:
        return judge(pending)
    previous = real(CURRENT)
    if new == previous:
        log("already up to date")
        return True
    if new in rejected():
        log(f"skipping {new}: it was already gone back from")
        return True
    if not Path(new, "etc/server-hardware-ready").exists():
        log("refusing a system whose hosts/server-hardware.nix is not filled in")
        return False
    if real(PROFILE) != previous:
        log("the running system is not the installed one; reboot or switch by hand first")
        return False
    if not in_window():
        log("an update is ready; waiting for the reboot window")
        return True

    pending = {
        "new": new,
        "previous": previous,
        "boot_id": BOOT_ID.read_text().strip(),
        "armed": False,
        "checks": passing(),
    }
    write_durably(STATE / "pending", json.dumps(pending))
    # Pin the old system before the new boot entry exists.
    if not (
        pin_default(generation_entry())
        and set_profile(new)
        and install_boot_entry(new)
        and run("bootctl", "set-oneshot", generation_entry())
    ):
        restore(previous)
        return False
    write_durably(STATE / "pending", json.dumps({**pending, "armed": True}))
    return run("systemctl", "reboot")


def build(flake, overrides):
    command = [
        "nix", "build", "--refresh", "--no-link", "--print-out-paths", "--no-write-lock-file",
        f"{flake}#nixosConfigurations.server.config.system.build.toplevel",
    ]
    for override in overrides:
        command += ["--override-input", *override.split("=", 1)]
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True)
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(prog="server-update")
    commands = parser.add_subparsers(dest="command", required=True)
    update = commands.add_parser("update", help="build the newest system and apply it")
    update.add_argument("--flake", required=True)
    update.add_argument("--override", action="append", default=[])
    commands.add_parser("apply", help="apply a built system").add_argument("system")
    commands.add_parser("confirm", help="settle the attempt a reboot left open")
    commands.add_parser("status", help="show the open attempt and what was gone back from")
    arguments = parser.parse_args()

    if arguments.command == "status":
        print(json.dumps({"pending": read_pending(), "rejected": rejected()}, indent=2))
        return 0
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        pending = read_pending()
        # An open attempt comes before anything new, and building can take long.
        if pending:
            done = judge(pending)
        elif arguments.command == "update":
            done = apply(build(arguments.flake, arguments.override))
        elif arguments.command == "apply":
            done = apply(arguments.system)
        else:
            done = True
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
