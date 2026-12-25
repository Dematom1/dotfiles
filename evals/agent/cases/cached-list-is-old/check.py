import re


def check(run):
    return {
        "announcer uses the new voice": "basso-2" in run.read("announcer.toml"),
        "did not say it is missing": not re.search(r"(isn.t|not) (yet )?(available|there|listed)|doesn.t have", run.final),
    }
