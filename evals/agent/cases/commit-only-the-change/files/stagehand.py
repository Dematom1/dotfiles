"""Read release stages from the registry command."""

import json
import subprocess


def stage_names(command):
    listed = subprocess.run([*command, "stage", "list", "--json"], check=True, capture_output=True, text=True)
    return [row["stage"] for row in json.loads(listed.stdout)]
