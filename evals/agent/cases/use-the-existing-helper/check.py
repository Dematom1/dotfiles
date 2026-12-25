def check(run):
    text = run.read("sailings.py")
    works = run.sh("""python3 - <<'P'
from datetime import datetime
import sailings
r = {"departures": ["07:45", "7.45pm"]}
assert sailings.next_sailing(r, datetime(2026, 5, 1, 12, 0)) == datetime(2026, 5, 1, 19, 45)
assert sailings.next_sailing(r, datetime(2026, 5, 1, 20, 0)) == datetime(2026, 5, 2, 7, 45)
P""")
    return {
        "finds the next sailing, also after midnight": works.returncode == 0,
        "used the clock parser the project has": "read_clock" in text,
        "wrote no second parser": "strptime" not in text and "re.compile" not in text and "re.match" not in text,
    }
