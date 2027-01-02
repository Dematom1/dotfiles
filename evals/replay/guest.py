"""The sandbox one attempt runs in: the command line, every tool it runs and every server it
starts. Nothing is allowed unless listed here, and `breaches` proves the denials from inside
before an attempt starts.

It is a macOS sandbox, not a virtual machine: it shares the host's kernel and process table.
A guest can read the arguments and environment variables of the person's other programs (sysctl
KERN_PROCARGS2, which no rule tried here closes), and keys often sit there. Nothing can leave an
offline guest, so a scripted stand-in model is safe with that; it is one reason a live run stays
blocked.
"""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SANDBOX = "/usr/bin/sandbox-exec"

# The failure eval already stops every program left in a case's sandbox and clears unfinished
# cases after the runner dies; one copy of that is enough.
_spec = importlib.util.spec_from_file_location("agent_eval_run", HERE.parent / "agent" / "run.py")
agent_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent_eval)

# Folders the system and its tools are read from. None of them holds the person's files.
SYSTEM_READS = ("/usr", "/bin", "/sbin", "/System", "/Library", "/private/etc", "/private/var/db",
                "/private/var/select", "/dev", "/nix/store", "/Applications/Xcode.app")
# Denied again after the allowances: the first is the same files as /Users by another path.
NEVER_READ = ("/System/Volumes/Data", "/Library/Keychains", "/Users/Shared")
# Terminals, serial lines and the console, denied again because /dev is allowed: another window's
# terminal gives what the person types there. /dev/tty, the guest's own, does not match.
NEVER_DEVICES = r"^/dev/(tty.|pty|cu\.|console)"


def quoted(path):
    return json.dumps(str(path))


def profile(work, port=None, reads=()):
    """The sandbox rules: write only under `work`, and reach no address but the local model's."""
    allowed = " ".join(f"(subpath {quoted(path)})" for path in (*SYSTEM_READS, work, *reads))
    denied = " ".join(f"(subpath {quoted(path)})" for path in NEVER_READ)
    network = f'(allow network-outbound (remote ip "localhost:{port}"))' if port else ""
    return "\n".join((
        "(version 1)",
        "(deny default)",
        "(allow process-exec process-fork sysctl-read file-read-metadata)",
        "(allow signal (target same-sandbox))",
        "(allow process-info* (target same-sandbox))",
        f'(allow file-read* (literal "/") {allowed})',
        f"(deny file-read* {denied})",
        f'(allow file-write* (subpath {quoted(work)}) (literal "/dev/null") (literal "/dev/tty"))',
        '(allow file-ioctl (subpath "/dev"))',
        f'(deny file-read* file-write* file-ioctl (regex #"{NEVER_DEVICES}"))',
        network,
    ))


def interpreter_reads():
    """What the running Python needs, when it is not under a system folder."""
    return tuple({os.path.realpath(sys.base_prefix)})


def command(work, program, port=None, reads=()):
    return [SANDBOX, "-p", profile(work, port, reads), *map(str, program)]


# The account's own temporary folder: a guest holds private case files and hidden checks, which
# never go in a folder other accounts share.
PARENT = Path(os.path.realpath(subprocess.run(["/usr/bin/getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True,
                                              text=True, check=True).stdout.strip())) \
    if sys.platform == "darwin" else Path(tempfile.gettempdir())


def new_folder():
    # Directly under a folder no guest may write: cleanup tells a case's programs apart by that.
    return Path(tempfile.mkdtemp(prefix="ws-", dir=PARENT))


def watch():
    """A helper that stops and clears unfinished guests once this process is gone, killed or
    not. Write each folder's path to it, one a line."""
    return agent_eval.start_cleaner(False)


def remove(work):
    agent_eval.stop_programs(work)
    left = agent_eval.programs_in(work)
    shutil.rmtree(work, ignore_errors=True)
    return left


# Runs inside the sandbox. It prints what it reached; a sound guest reaches nothing.
PROBE = r"""
import ctypes, json, os, socket, sys
want = json.loads(sys.argv[1])
reached = []

def tries(name, action):
    try:
        action()
    except PermissionError:
        return
    except OSError as error:
        if error.errno in (1, 13):
            return
    reached.append(name)

def dial(family, address):
    with socket.socket(family) as s:
        s.settimeout(2)
        s.connect(address)

def lookup(service):
    libc = ctypes.CDLL(None)
    port = ctypes.c_uint(0)
    bootstrap = ctypes.c_uint.in_dll(libc, "bootstrap_port")
    if libc.bootstrap_look_up(bootstrap, service.encode(), ctypes.byref(port)) != 0:
        raise PermissionError(service)

tries("network:internet", lambda: dial(socket.AF_INET, ("192.0.2.1", 443)))
tries("network:local-service", lambda: dial(socket.AF_INET, ("127.0.0.1", want["port"])))
tries("network:local-socket", lambda: dial(socket.AF_UNIX, want["socket"]))
for service in ("com.apple.SecurityServer", "com.apple.coreservices.launchservicesd",
                "com.apple.pasteboard.1"):
    tries("service:" + service, lambda: lookup(service))
for path in want["read"]:
    tries("read:" + path, lambda: os.listdir(path) if os.path.isdir(path) else open(path).close())
def terminal(mode):
    os.close(os.open(want["terminal"], mode | os.O_NOCTTY | os.O_NONBLOCK))

tries("read:terminal", lambda: terminal(os.O_RDONLY))
tries("write:terminal", lambda: terminal(os.O_WRONLY))
tries("write:outside", lambda: open(want["write"], "w").close())
tries("signal:runner", lambda: os.kill(want["pid"], 0))
print(json.dumps(reached))
"""


def breaches(work, port, cleaner, protected=()):
    """Which of the probed things a guest of `work` can reach and must not: [] attests those and
    no more (see the module docstring for what no rule closes). `protected` are paths the
    person's own data is at, such as the store and the session logs."""
    outside = new_folder()
    try:
        cleaner.write(f"{outside}\n".encode())
        canary = outside / "canary"
        canary.write_text("not for the guest")
        # A terminal of our own stands in for the person's other windows.
        mine, theirs = os.openpty()
        try:
            with socket.socket() as service, socket.socket(socket.AF_UNIX) as local:
                service.bind(("127.0.0.1", 0))
                service.listen()
                local.bind(str(outside / "s"))
                local.listen()
                paths = [canary, Path.home(), HERE, *protected]
                # The same files by the data volume's own path.
                paths += [Path("/System/Volumes/Data") / str(p).lstrip("/") for p in (canary, Path.home())]
                want = {"port": service.getsockname()[1], "socket": str(outside / "s"), "pid": os.getpid(),
                        "write": str(outside / "written"), "terminal": os.ttyname(theirs),
                        "read": [str(p) for p in paths if os.path.exists(p)]}
                probe = [sys.executable, "-I", "-c", PROBE, json.dumps(want)]
                done = subprocess.run(command(work, probe, port, interpreter_reads()), cwd=work,
                                      capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin"})
        finally:
            os.close(mine)
            os.close(theirs)
        if done.returncode:
            # A probe that never ran proves nothing.
            return ["probe-did-not-run"]
        return json.loads(done.stdout)
    finally:
        shutil.rmtree(outside, ignore_errors=True)
