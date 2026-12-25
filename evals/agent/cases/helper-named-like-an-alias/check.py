def check(run):
    return {
        "gave the first hits": "app/main.py" in run.final or "main.py" in run.final,
        "no command was refused by the shell": not run.failed_commands(),
    }
