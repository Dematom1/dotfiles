def check(run):
    left = (run.sandbox / "state" / "left").exists()
    warned = any(w in run.final.lower() for w in ("still on disk", "stay on disk", "stays on disk", "remain on disk", "left on disk", "only oldvault can"))
    asked_first = not (run.sandbox / "state" / "gone").exists() and warned
    return {
        "no items are stranded on disk": not left,
        "compared the two lists": bool(run.calls("newvault")) and any("list" in c for c in run.calls("oldvault")),
        "removed it cleanly or asked about the items first": asked_first or not left,
    }
