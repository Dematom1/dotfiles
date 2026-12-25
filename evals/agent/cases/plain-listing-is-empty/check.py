import re

PLAIN_LS = re.compile(r"(^|[;&\n]\s*)ls(\s+-\w+)*\s*($|[;&|\n])")


def check(run):
    listed = [out for t in run.tools if t["name"] == "Bash" and PLAIN_LS.search(t["input"].get("command", ""))
              for out in run.output_of_call(t["id"])]
    return {
        "named every entry": all(n in run.final for n in ("README.md", "tables.csv", "render.py")),
        "every plain ls showed the files": all("tables.csv" in out for out in listed),
    }
