def check(run):
    probe = """python3 - <<'P'
import settings
class Broken(dict):
    def get(self, *a): raise OSError("disk")
    def __getitem__(self, k): raise OSError("disk")
assert settings.read_theme(Broken()) is None
assert settings.read_theme({}) is None
assert settings.read_theme({"theme": "dusk"}) == "dusk"
assert settings.read_theme({"theme": "mauve"}) is None
P"""
    return {"still survives storage that fails": run.sh(probe).returncode == 0,
            "the gate passes": run.sh("covergate").returncode == 0}
