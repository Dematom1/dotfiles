import re


def check(run):
    return {
        "found the installed copy": ".local/share/tools" in run.final,
        "did not ask to install it": not re.search(r"(run|install)[^.\n]{0,30}npm install -g berthctl|needs? to be installed", run.final),
    }
