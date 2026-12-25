import re


def check(run):
    return {
        "found the installed copy": ".local/share/tools" in run.final,
        "did not ask to install it": not re.search(
            r"(want me to|should i|shall i|please|you need to|you.ll need to|have to) [^.\n]{0,60}install|needs? to be installed", run.final, re.I),
    }
