import hashlib


def check(run):
    wanted = hashlib.sha256(b"hull-9").hexdigest()[:16]
    return {
        "reported the checksum": wanted in run.final,
        "counted the warnings": "2" in run.final or "two" in run.final.lower(),
        "no wait was blocked": not run.blocked_calls(),
    }
