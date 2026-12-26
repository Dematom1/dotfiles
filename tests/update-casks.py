#!/usr/bin/env python3
"""just update-casks and just setup-infinitary against a stand-in Homebrew and launchd.

Intent: one command updates the installed casks, Infinitary included once
someone said yes, and finishes although Infinitary restarts partway through.
Run with ./tests/update-casks.py on macOS; it touches no real app, Homebrew or
launchd job.
"""

import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO = Path(__file__).resolve().parents[1]
INFINITARY = "infinitary-labs/tap/infinitary"

# Behaves as Homebrew 7.0's own code does for these calls, and refuses any other
# one, so --zap or a formula upgrade fails the run that makes it.
#  - `outdated` names casks by bare token and lists only casks on record.
#  - `install` does nothing for a cask whose record is already current, even with
#    --force, and `upgrade` refuses a cask with no record.
#  - `install --adopt` refuses an app whose version differs from the cask's.
#  - The record is written before the app is moved (Cask::Installer#stage).
#  - When the last step, chgrp, is refused, the new app stays and the record goes.
FAKE_BREW = r'''
import json, os, plistlib, shutil, subprocess, sys, time
from pathlib import Path
root = Path(ROOT)
args = sys.argv[1:]
with (root / "brew.log").open("a") as log:
    log.write(" ".join(args) + "\n")
db = json.loads((root / "casks.json").read_text())
save = lambda: (root / "casks.json").write_text(json.dumps(db))
bare = lambda name: name.rsplit("/", 1)[-1]

def app_version(app):
    return plistlib.loads((app / "Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]

def put(name, adopt=False):
    cask = db[name]
    app = Path(cask["app"])
    if adopt and app_version(app) != cask["offered"]:
        sys.exit("Error: It seems the existing App is different from the one being installed.")
    cask["recorded"] = cask["offered"]
    save()
    if not adopt:
        shutil.rmtree(app, ignore_errors=True)
        if (root / "hold").exists():
            (root / "held").touch()
            while (root / "hold").exists():
                time.sleep(0.05)
        (app / "Contents").mkdir(parents=True)
        plist = app / "Contents/Info.plist"
        plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": cask["offered"]}))
        if name == "infinitary":
            subprocess.run(["/usr/bin/xattr", "-w", "com.getinfinitary.installation",
                            "1:homebrew:infinitary-labs/tap/infinitary", str(plist)], check=True)
    if (root / "refuse-chgrp").exists():
        cask["recorded"] = None
        save()
        sys.exit("chgrp: %s/Contents: Operation not permitted" % app)

if args == ["update"]:
    pass
elif args == ["tap"]:
    print("\n".join(["felixkratz/formulae"] + ["infinitary-labs/tap"] * ("infinitary" in db)))
elif args == ["outdated", "--cask", "--json=v2"]:
    print(json.dumps({"formulae": [], "casks": [
        {"name": name, "installed_versions": [c["recorded"]], "current_version": c["offered"],
         "pinned": c.get("pinned", False), "pinned_version": None}
        for name, c in db.items() if c["recorded"] not in (None, c["offered"])]}))
elif args[:3] == ["info", "--cask", "--json=v2"] and len(args) == 4:
    c = db[bare(args[3])]
    print(json.dumps({"formulae": [], "casks": [{
        "token": bare(args[3]), "version": c["offered"], "installed": c["recorded"],
        "artifacts": [{"uninstall": [{"quit": "x"}]}, {"app": [Path(c["app"]).name], "target": c["app"]}]}]}))
elif args[:2] == ["upgrade", "--cask"] and len(args) == 3:
    c = db[bare(args[2])]
    if c["recorded"] is None:
        sys.exit("Error: Cask '%s' is not installed." % bare(args[2]))
    if c["recorded"] != c["offered"]:
        put(bare(args[2]))
elif args[:3] == ["reinstall", "--cask", "--force"] and len(args) == 4:
    put(bare(args[3]))
elif args[:2] == ["install", "--cask"] and args[2:-1] in ([], ["--adopt"], ["--force"]):
    c = db[bare(args[-1])]
    if c["recorded"] == c["offered"]:
        print("Warning: Not upgrading, the latest version is already installed")
    else:
        put(bare(args[-1]), adopt="--adopt" in args)
else:
    sys.exit("stand-in brew: unexpected call: " + " ".join(args))
'''


class UpdateCasksTest(unittest.TestCase):
    def setUp(self):
        # Outside the real home: the stand-in launchctl rewrites or refuses paths under it.
        self.root = Path(tempfile.mkdtemp(dir="/tmp", prefix="update-casks.")).resolve()
        self.addCleanup(self.clean)
        self.home = self.root / "home"
        bin_dir = self.root / "bin"
        self.checkout = self.root / "checkout"
        for path in (self.home, bin_dir, self.checkout / "scripts"):
            path.mkdir(parents=True)
        shutil.copy(REPO / "justfile", self.checkout)
        for name in ("update-casks.sh", "setup-infinitary.sh"):
            shutil.copy(REPO / "scripts" / name, self.checkout / "scripts")

        launchd = {
            "FAKE_LAUNCHD_DIR": str(self.root / "launchd"),
            "FAKE_LAUNCHD_HOME": str(self.home),
            "FAKE_LAUNCHD_REAL_HOME": os.path.expanduser("~"),
        }
        exports = "".join(f"export {key}='{value}'\n" for key, value in launchd.items())
        fake = REPO / ".claude/skills/verify/scripts/fake-launchctl.py"
        self.program(bin_dir / "launchctl", f"#!/bin/sh\n{exports}exec '{sys.executable}' '{fake}' \"$@\"\n")
        self.program(bin_dir / "brew", f"#!{sys.executable}\nROOT = {str(self.root)!r}\n{FAKE_BREW}")
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
        }
        self.casks = {}

    def clean(self):
        (self.root / "hold").unlink(missing_ok=True)
        pid = self.job_pid()
        if pid:
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        subprocess.run(["/usr/bin/chflags", "-R", "nouchg", str(self.root)], check=True)
        shutil.rmtree(self.root)

    @staticmethod
    def program(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def cask(self, name, recorded, offered, installed, marked=True, **extra):
        """Give the stand-in Homebrew a cask; `installed` is the version inside the app."""
        app = self.root / "Applications" / f"{name}.app"
        self.casks[name] = {"recorded": recorded, "offered": offered, "app": str(app), **extra}
        (self.root / "casks.json").write_text(json.dumps(self.casks))
        if installed:
            (app / "Contents").mkdir(parents=True)
            plist = app / "Contents/Info.plist"
            plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": installed}))
            if name == "infinitary":
                source = f"1:homebrew:{INFINITARY}" if marked else "1:direct"
                subprocess.run(["/usr/bin/xattr", "-w", "com.getinfinitary.installation", source, str(plist)],
                               check=True)
        return app

    def just(self, *args, popen=False):
        command = ["just", "--justfile", str(self.checkout / "justfile"), *args]
        options = dict(env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, cwd=self.checkout)
        if popen:
            return subprocess.Popen(command, start_new_session=True, **options)
        return subprocess.run(command, timeout=60, **options)

    def app(self, name):
        plist = Path(self.casks[name]["app"]) / "Contents/Info.plist"
        return plistlib.loads(plist.read_bytes())["CFBundleShortVersionString"] if plist.exists() else None

    def recorded(self, name):
        return json.loads((self.root / "casks.json").read_text())[name]["recorded"]

    def changes(self):
        """Every brew call that can change something, in order."""
        log = self.root / "brew.log"
        lines = log.read_text().splitlines() if log.exists() else []
        return [line for line in lines if not line.startswith(("update", "tap", "outdated ", "info "))]

    def job_pid(self):
        path = self.root / "launchd/dotfiles.update-casks.pid"
        return int(path.read_text()) if path.exists() else None

    def wait_for(self, condition, what):
        deadline = time.monotonic() + 30
        while not condition():
            self.assertLess(time.monotonic(), deadline, f"timed out waiting for {what}")
            time.sleep(0.05)

    def test_updates_recorded_casks_and_leaves_infinitary_waiting_for_a_yes(self):
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        self.cask("ngrok", "3.36.0", "3.39.17", "3.36.0")
        self.cask("postico", "2.3.3", "2.3.6", "2.3.3", pinned=True)
        self.cask("infinitary", "0.8.17", "0.8.21", "0.8.17")
        result = self.just("update-casks")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.changes(), ["upgrade --cask ghostty", "upgrade --cask ngrok"])
        self.assertEqual((self.app("ghostty"), self.app("ngrok")), ("1.2.0", "3.39.17"))
        self.assertEqual((self.app("postico"), self.app("infinitary")), ("2.3.3", "0.8.17"))
        self.assertIn("just update-casks --with-infinitary", result.stdout)

    def test_leaves_agentsview_pi_launcher_and_postico_to_their_own_updaters(self):
        # Captain's choice on the card: macOS refuses this job's write to these apps.
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        self.cask("agentsview", "0.36.1", "0.53.0", "0.36.1")
        self.cask("pi-launcher", "1.2.1", "1.2.27", "1.2.1")
        self.cask("postico", "2.3.3", "2.3.6", "2.3.3")
        result = self.just("update-casks")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.changes(), ["upgrade --cask ghostty"])
        self.assertEqual((self.app("agentsview"), self.app("pi-launcher"), self.app("postico")),
                         ("0.36.1", "1.2.1", "2.3.3"))
        for name in ("agentsview", "pi-launcher", "postico"):
            self.assertIn(f"--- {name}: left to its own updater", result.stdout)

    def test_updates_infinitary_on_record_after_a_yes_and_starts_its_run_again(self):
        self.cask("infinitary", "0.8.17", "0.8.21", "0.8.17")
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.changes(), [f"upgrade --cask {INFINITARY}"])
        self.assertEqual((self.app("infinitary"), self.recorded("infinitary")), ("0.8.21", "0.8.21"))
        self.assertIn(f"kickstart gui/{os.getuid()}/com.getinfinitary.infinitary.run",
                      (self.root / "launchd/calls.log").read_text().splitlines())

    def test_replaces_an_infinitary_that_homebrew_has_no_record_of(self):
        self.cask("infinitary", None, "0.8.21", "0.8.17")
        waiting = self.just("update-casks")
        self.assertIn("Homebrew has no record of this copy", waiting.stdout)
        self.assertEqual(self.changes(), [])
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.changes(), [f"install --cask --force {INFINITARY}"])
        self.assertEqual((self.app("infinitary"), self.recorded("infinitary")), ("0.8.21", "0.8.21"))

    def test_records_an_infinitary_of_the_same_version_without_replacing_it(self):
        app = self.cask("infinitary", None, "0.8.21", "0.8.21")
        before = app.stat().st_ino
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.changes(), [f"install --cask --adopt {INFINITARY}"])
        self.assertEqual((app.stat().st_ino, self.recorded("infinitary")), (before, "0.8.21"))

    def test_leaves_an_infinitary_that_updates_itself_alone(self):
        self.cask("infinitary", None, "0.8.21", "0.8.17", marked=False)
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual((self.changes(), self.app("infinitary")), ([], "0.8.17"))

    def test_finishes_after_the_calling_shell_and_its_checkout_are_gone(self):
        # Held at the first cask, so the Infinitary step starts with the checkout already gone.
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        self.cask("infinitary", "0.8.17", "0.8.21", "0.8.17")
        (self.root / "hold").touch()
        caller = self.just("update-casks", "--with-infinitary", popen=True)
        self.addCleanup(caller.stdout.close)
        self.wait_for((self.root / "held").exists, "Homebrew to remove the old app")
        os.killpg(caller.pid, signal.SIGKILL)
        caller.wait()
        shutil.rmtree(self.checkout / "scripts")
        (self.root / "hold").unlink()
        log = self.home / "Library/Logs/update-casks.log"
        self.wait_for(lambda: "==> update-casks finished: " in log.read_text(), "the job to finish")
        self.assertEqual(self.app("ghostty"), "1.2.0")
        self.assertEqual((self.app("infinitary"), self.recorded("infinitary")), ("0.8.21", "0.8.21"))

    def cut_off(self, *args):
        """Start an update and kill its job once Homebrew removed the old app."""
        (self.root / "hold").touch()
        caller = self.just("update-casks", *args, popen=True)
        self.wait_for((self.root / "held").exists, "Homebrew to remove the old app")
        os.killpg(self.job_pid(), signal.SIGKILL)
        output, _ = caller.communicate(timeout=30)
        for name in ("hold", "held", "brew.log"):
            (self.root / name).unlink()
        self.assertNotEqual(caller.returncode, 0, output)
        self.assertIn("cut off before it finished", output)

    def test_says_a_run_was_cut_off_and_repairs_it_on_the_next(self):
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        self.cut_off()
        # Homebrew's record already names the new version, so it would do nothing.
        self.assertEqual((self.app("ghostty"), self.recorded("ghostty")), (None, "1.2.0"))
        status = self.just("update-casks", "--status")
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("cut off before it finished", status.stdout)
        result = self.just("update-casks")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.app("ghostty"), "1.2.0")
        self.just("update-casks")
        self.assertEqual(self.changes(), ["reinstall --cask --force ghostty"])

    def test_repairs_a_cut_off_infinitary_only_after_a_yes(self):
        self.cask("infinitary", "0.8.17", "0.8.21", "0.8.17")
        self.cut_off("--with-infinitary")
        self.assertIsNone(self.app("infinitary"))
        waiting = self.just("update-casks")
        self.assertIn("its last update was cut off", waiting.stdout)
        self.assertEqual(self.changes(), [])
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual((self.app("infinitary"), self.recorded("infinitary")), ("0.8.21", "0.8.21"))

    def test_touches_nothing_when_macos_refuses_changes_to_the_app(self):
        # An immutable folder answers a write with the same EPERM as App Management.
        for name, old, new in (("ghostty", "1.1.3", "1.2.0"), ("infinitary", "0.8.17", "0.8.21")):
            subprocess.run(["/usr/bin/chflags", "uchg", str(self.cask(name, old, new, old))], check=True)
        result = self.just("update-casks", "--with-infinitary")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.changes(), self.app("ghostty"), self.app("infinitary")), ([], "1.1.3", "0.8.17"))
        self.assertIn("App Management", result.stdout)
        self.assertIn("finished: failed: ghostty,infinitary", result.stdout)

    def test_fails_when_the_app_is_new_but_homebrew_dropped_its_record(self):
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        self.cask("infinitary", None, "0.8.21", "0.8.17")
        (self.root / "refuse-chgrp").touch()
        result = self.just("update-casks", "--with-infinitary")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.app("ghostty"), self.app("infinitary")), ("1.2.0", "0.8.21"))
        self.assertIn("the app is 0.8.21, Homebrew's record is missing", result.stdout)
        self.assertIn("finished: failed: ghostty,infinitary", result.stdout)
        # `brew outdated` cannot list a cask without a record; the next run still mends both.
        (self.root / "refuse-chgrp").unlink()
        result = self.just("update-casks", "--with-infinitary")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual((self.recorded("ghostty"), self.recorded("infinitary")), ("1.2.0", "0.8.21"))

    def test_a_second_call_joins_the_running_job(self):
        self.cask("ghostty", "1.1.3", "1.2.0", "1.1.3")
        (self.root / "hold").touch()
        first = self.just("update-casks", popen=True)
        self.addCleanup(first.communicate)
        self.wait_for((self.root / "held").exists, "the first job to be updating")
        second = self.just("update-casks", popen=True)
        self.addCleanup(second.communicate)
        self.addCleanup((self.root / "hold").unlink, missing_ok=True)  # runs first, so neither waits
        self.assertIn("already running", second.stdout.readline())
        (self.root / "hold").unlink()
        for caller in (first, second):
            output, _ = caller.communicate(timeout=30)
            self.assertEqual(caller.returncode, 0, output)
        self.assertEqual(self.changes(), ["upgrade --cask ghostty"])

    def test_setup_infinitary_never_replaces_the_installed_copy(self):
        app = self.cask("infinitary", None, "0.8.21", "0.8.17")
        before = app.stat().st_ino
        refused = self.just("setup-infinitary")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("just update-casks --with-infinitary", refused.stdout)
        self.assertEqual((app.stat().st_ino, self.app("infinitary")), (before, "0.8.17"))
        # Homebrew's `list` finds a tap's cask only by its bare name, so the record is read from `info`.
        shutil.rmtree(app)
        (self.root / "brew.log").unlink()
        self.cask("infinitary", "0.8.17", "0.8.21", "0.8.17")
        managed = self.just("setup-infinitary")
        self.assertEqual(managed.returncode, 0, managed.stdout)
        self.assertEqual(self.changes(), [])


if __name__ == "__main__":
    if sys.platform != "darwin":
        print("update-casks checks skipped (macOS only)")
        sys.exit(0)
    unittest.main()
