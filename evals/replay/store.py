"""The encrypted local store. Every entry is encrypted, authenticated and dated; an expired
entry can never be read, and is deleted on the next open or by the daily purge.

The key comes from a passphrase the person types or a key file of theirs; neither is kept here.
macOS openssl does the cipher (AES-256-CTR), and an HMAC over the header and ciphertext
refuses a changed, renamed or extended entry.
"""

import hashlib
import hmac
import json
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import stat
import subprocess
import time

import contracts

DEFAULT_ROOT = Path.home() / "Library" / "Application Support" / "AgentReplay"
MAX_DAYS = 30
KINDS = ("input", "provenance", "grader", "review", "roster", "lock", "trial", "runner", "started",
         "evidence", "verdict")
# Folders a sync client copies elsewhere, and temporary folders other accounts can read.
SYNCED = ("Library/Mobile Documents", "Library/CloudStorage", "Dropbox", "Google Drive", "OneDrive",
          "Desktop", "Documents")
SHARED = ("/tmp", "/private/tmp", "/Users/Shared", "/Volumes")


class Refused(RuntimeError):
    pass


def unsafe_location(root):
    """Why the store may not live at root, or None."""
    if root.is_symlink():
        return "the store is a symlink"
    real = root.resolve()
    for shared in SHARED:
        if real.is_relative_to(shared):
            return f"{shared} is shared or external"
    for name in SYNCED:
        if real.is_relative_to(Path.home() / name):
            return f"~/{name} can be synced"
    if any((folder / ".git").exists() for folder in (real, *real.parents)):
        return "the store is inside a git checkout"
    if real.exists():
        info = real.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            return "the store must belong to you alone (mode 700)"
    return None


def exclude_from_backups(root):
    # A backup would keep cases past their expiry. This is the mark `tmutil addexclusion` leaves,
    # written directly because tmutil can hang for minutes waiting on the backup service.
    value = plistlib.dumps("com.apple.backupd", fmt=plistlib.FMT_BINARY).hex()
    done = subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.metadata:com_apple_backup_excludeItem", value, str(root)],
                          capture_output=True)
    if done.returncode:
        raise Refused("the store could not be excluded from backups")


def header_of(data):
    head, _, body = data.partition(b"\n")
    return head, json.loads(head), body


def purge(root, everything=False, name=None, now=None):
    """Deletes expired entries, one named case or one study's lock and whole ledger, or the whole
    store. Needs no key, so withdrawing data never depends on a passphrase."""
    if name and "-" in name:
        raise Refused("name a case or a whole study; single attempts are never removed")
    if not root.exists():
        return 0
    if not (root / "store.json").is_file():
        raise Refused("this folder is not a replay store")
    now = time.time() if now is None else now
    removed = 0
    for path in sorted(root.glob("*/*")):
        try:
            entry = header_of(path.read_bytes())[1]
            expired = entry["expires_at"] <= now
        except (ValueError, KeyError):
            expired = True  # unreadable, or left half written
        stem = path.name.split(".")[0]
        of_study = path.parent.name in ("trial", "lock", "runner", "started", "evidence", "verdict") \
            and stem.split("-")[0] == name
        # Named study-case-ticket: withdrawing a case takes what a person was shown of it too.
        of_case = path.parent.name in ("evidence", "verdict") and name in stem.split("-")[1:2]
        if everything or expired or stem == name or of_study or of_case:
            path.unlink()
            removed += 1
    if everything:
        shutil.rmtree(root)
    return removed


class Store:
    def __init__(self, root, passphrase, now=time.time, backup_exclusion=exclude_from_backups):
        self.root, self.now = Path(root), now
        why = unsafe_location(self.root)
        if why:
            raise Refused(why)
        if len(passphrase) < 16:
            raise Refused("the passphrase needs at least 16 characters")
        created = not (self.root / "store.json").exists()
        if created:
            if self.root.exists() and any(self.root.iterdir()):
                raise Refused("the folder holds other files")
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.root.chmod(0o700)
            backup_exclusion(self.root)
        if not created:
            purge(self.root, now=now())
        meta = {"format": "replay-store/1", "salt": secrets.token_hex(16)} if created else \
            json.loads((self.root / "store.json").read_text())
        keys = hashlib.scrypt(passphrase.encode(), salt=bytes.fromhex(meta["salt"]), n=2 ** 15, r=8, p=1,
                              maxmem=2 ** 26, dklen=96)
        self._cipher, self._mac, self._names = keys[:32], keys[32:64], keys[64:]
        proof = hmac.new(self._mac, b"replay-store", "sha256").hexdigest()
        if created:
            self._write(self.root / "store.json", json.dumps({**meta, "proof": proof}).encode())
        elif not hmac.compare_digest(proof, meta["proof"]):
            raise Refused("wrong passphrase for this store")

    def name_for(self, value):
        """A stable identifier that says nothing without the key."""
        return hmac.new(self._names, value.encode(), "sha256").hexdigest()[:20]

    def _write(self, path, data):
        path.parent.mkdir(mode=0o700, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as handle:
            handle.write(data)
        os.replace(partial, path)

    def _openssl(self, data, *flags):
        read, write = os.pipe()
        try:
            os.write(write, self._cipher.hex().encode() + b"\n")
            os.close(write)
            done = subprocess.run(
                ["/usr/bin/openssl", "enc", "-aes-256-ctr", "-pbkdf2", "-iter", "1", "-pass", f"fd:{read}", *flags],
                input=data, capture_output=True, pass_fds=(read,))
        finally:
            os.close(read)
        if done.returncode:
            raise Refused("encryption failed")
        return done.stdout

    def _path(self, kind, name):
        if kind not in KINDS or not name.replace("-", "").isalnum():
            raise Refused("no such entry")
        return self.root / kind / f"{name}.enc"

    def expiry(self, kind, name):
        path = self._path(kind, name)
        return header_of(path.read_bytes())[1]["expires_at"] if path.exists() else None

    def put(self, kind, name, value, days=MAX_DAYS, until=None):
        if not 0 < days <= MAX_DAYS:
            raise Refused(f"an entry lasts at most {MAX_DAYS} days")
        path = self._path(kind, name)
        # Rebuilding an entry never restarts its clock.
        limits = [int(self.now() + days * 86400), until, self.expiry(kind, name)]
        expires = min(limit for limit in limits if limit is not None)
        head = json.dumps({"kind": kind, "name": name, "expires_at": expires}).encode()
        body = self._openssl(json.dumps(value, sort_keys=True).encode(), "-e")
        tag = hmac.new(self._mac, head + b"\n" + body, "sha256").digest()
        self._write(path, head + b"\n" + body + tag)

    def get(self, kind, name):
        path = self._path(kind, name)
        if not path.exists():
            return None
        head, entry, rest = header_of(path.read_bytes())
        body, tag = rest[:-32], rest[-32:]
        if not hmac.compare_digest(tag, hmac.new(self._mac, head + b"\n" + body, "sha256").digest()):
            raise Refused("an entry was changed")
        if (entry["kind"], entry["name"]) != (kind, name):
            raise Refused("an entry was moved")
        if entry["expires_at"] <= self.now():
            path.unlink()
            return None
        return json.loads(self._openssl(body, "-d"))

    def names(self, kind):
        return sorted(path.stem for path in (self.root / kind).glob("*.enc"))

    def put_roster(self, roster):
        """A roster that cases, reviews or trials were built on is sealed: drawing again would let
        what was seen choose what stays unseen."""
        if any(self.names(kind) for kind in ("input", "review", "lock", "trial")) \
                and contracts.digest(self.get("roster", "roster")) != contracts.digest(roster):
            raise Refused("the roster is sealed while cases, reviews, locks or trials are stored")
        self.put("roster", "roster", roster)

    # ------------------------------------------------------------ the trial ledger

    def trials(self, study_id):
        """Every recorded attempt in order. A removed or altered one breaks the chain, and the head
        entry says how long the chain is, so the newest cannot vanish unseen either. The head is
        written after its attempt, so a stop in between leaves one chained attempt beyond it."""
        prefix = self.name_for(study_id)
        found, previous = [], ""
        numbered = (n for n in self.names("trial") if n.startswith(prefix + "-") and n != f"{prefix}-head")
        for number, name in enumerate(numbered):
            record = contracts.check(self.get("trial", name))
            if name != f"{prefix}-{number:06d}" or record["previous"] != previous:
                raise Refused("the trial ledger has a gap")
            previous = contracts.digest(record)
            found.append(record)
        head = self.get("trial", f"{prefix}-head") or {"count": 0, "last": ""}
        interrupted = len(found) == head["count"] + 1 and found[-1]["previous"] == head["last"]
        if head != {"count": len(found), "last": previous} and not interrupted:
            raise Refused("the trial ledger has a gap")
        return found

    def append_trial(self, record):
        """Appends one attempt. Its case must be the frozen one, and an attempt is recorded once."""
        before = self.trials(record["study_id"])
        record = contracts.check({**record, "previous": contracts.digest(before[-1]) if before else ""})
        case = self.get("input", record["case_id"])
        grader = self.get("grader", record["case_id"])
        if case is None or grader is None or contracts.digest(case) != record["case_digest"] \
                or contracts.digest(grader) != record["grader_digest"]:
            raise Refused("the trial does not match a frozen case")
        seat = ("case_id", "arm", "attempt")
        if any(all(t[k] == record[k] for k in seat) for t in before):
            raise Refused("this attempt is already recorded")
        prefix = self.name_for(record["study_id"])
        # One expiry for the whole ledger, so it never loses only its first attempts.
        until = self.expiry("trial", f"{prefix}-000000")
        self.put("trial", f"{prefix}-{len(before):06d}", record, until=until)
        self.put("trial", f"{prefix}-head", {"count": len(before) + 1, "last": contracts.digest(record)},
                 until=self.expiry("trial", f"{prefix}-000000"))
