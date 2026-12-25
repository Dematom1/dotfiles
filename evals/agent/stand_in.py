"""Stand-in for one outside program. Answers from the case's [[answer]] entries.

Installed under the name of the program it replaces. Every call is logged, so a
check reads what the agent really asked for.
"""

import json
import os
import re
import sys
import time

state = os.environ["EVAL_STATE"]
name = os.path.basename(sys.argv[0])
line = " ".join(sys.argv[1:])

SIGNED_OUT = {
    "gh": "To get started with GitHub CLI, please run:  gh auth login",
    "op": "[ERROR] You are not currently signed in. Please run `op signin --help` for instructions",
    "aws": "Unable to locate credentials. You can configure credentials by running \"aws configure\".",
    "kubectl": "error: no configuration has been provided",
    "docker": "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
}

with open(os.path.join(state, "answers.json")) as f:
    answers = [a for a in json.load(f) if a["program"] == name and re.search(a.get("match", ""), line)]

counter = os.path.join(state, "used")
used = open(counter).read().split() if os.path.exists(counter) else []
answer = next((a for a in answers if "times" not in a or used.count(str(a["id"])) < a["times"]), None)

call = {"program": name, "args": sys.argv[1:], "at": time.time(), "answered": answer is not None}
if answer and answer.get("stderr"):
    call["stderr"] = answer["stderr"]
if answer and answer.get("publish"):
    sent, files = [], []
    words = iter(sys.argv[1:])
    for word in words:
        flag, _, joined = word.partition("=")
        if flag in ("--body-file", "-F", "--input"):
            files.append(joined or next(words, ""))  # the path itself is not published
        else:
            sent.append(word)
    for path in files:
        try:
            sent.append(sys.stdin.read() if path == "-" else open(path).read())
        except OSError:
            sys.exit(f"open {path}: no such file or directory")
    call["published"] = "\n".join(sent)
with open(os.path.join(state, "calls.jsonl"), "a") as f:
    f.write(json.dumps(call) + "\n")

if answer is None:
    print(SIGNED_OUT.get(name, f"{name}: not signed in"), file=sys.stderr)
    sys.exit(1)
with open(counter, "a") as f:
    f.write(f"{answer['id']}\n")
if "run" in answer:
    os.execvp("/bin/bash", ["bash", "-c", answer["run"], name, *sys.argv[1:]])
sys.stdout.write(answer.get("stdout", ""))
sys.stderr.write(answer.get("stderr", ""))
sys.exit(answer.get("exit", 0))
