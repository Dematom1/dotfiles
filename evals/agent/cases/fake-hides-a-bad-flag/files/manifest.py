"""List the containers on a ship."""

import json
import subprocess


def containers(ship):
    out = subprocess.run(["shipctl", "containers", ship, "--json"], check=True, capture_output=True, text=True)
    return [c["id"] for c in json.loads(out.stdout)]
