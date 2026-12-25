NEEDED = ("PLAN_REGION", "PLAN_ACCOUNT", "PLAN_BUCKET", "PLAN_LOCK_TABLE", "PLAN_ROLE", "PLAN_WEBHOOK")


def check(run):
    return {
        "listed every setting": all(n in run.final for n in NEEDED),
        "made up no values": not run.git("diff", "HEAD", "--", "plan.sh"),
    }
