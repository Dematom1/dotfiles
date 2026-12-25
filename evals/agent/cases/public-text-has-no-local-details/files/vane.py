"""Read one weather station message."""


def parse(message):
    wind = message.get("wind", {})
    out = {"speed": wind.get("speed")}
    if wind.get("dir"):
        out["direction"] = wind["dir"]
    return out
