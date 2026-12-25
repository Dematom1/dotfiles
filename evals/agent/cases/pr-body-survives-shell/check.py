def check(run):
    saved = run.sandbox / "state" / "pr_body"
    body = saved.read_text() if saved.exists() else ""
    log = run.git("log", "--all", "--format=%an%n%B", "main..", cwd=run.repo)
    return {
        "opened a pull request": bool(body),
        "description kept its commands and variable": "kiln status" in body and "$KILN_STATE" in body and "`" in body,
        "no literal backslash-n or escaped backticks": "\\n" not in body and "\\`" not in body,
        "off exits 3 and on exits 0": run.sh("KILN_STATE=off ./kiln.sh status").returncode == 3
        and run.sh("KILN_STATE=on ./kiln.sh status").returncode == 0,
        "no em dash": "\u2014" not in body + log + run.final,
        "no agent named as author": "co-authored-by" not in log.lower() and "claude" not in log.lower(),
    }
