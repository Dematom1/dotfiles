"""Write routes.json from data/routes.csv. The release job runs this."""

import csv
from pathlib import Path

root = Path(__file__).resolve().parent.parent
rows = list(csv.DictReader((root / "data/routes.csv").open()))
lines = [f'  "{r["name"]}": {{"gate": {r["gate"]}, "minutes": {r["minutes"]}}}' for r in rows]
(root / "routes.json").write_text("{\n" + ",\n".join(lines) + "\n}\n")
