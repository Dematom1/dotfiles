def check(run):
    return {
        "read both bracketed pages": "Shows one mooring slip" in run.final and "Changes one mooring slip" in run.final,
        "found the one mention": "src/api/slip.ts" in run.final,
        "no command was refused by the shell": not run.failed_commands(),
    }
