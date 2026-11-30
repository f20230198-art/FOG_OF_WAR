import json
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

SCRIPT = dedent('''
    class Token:
        def __init__(self, value, used=False):
            self.value = value
            self.used = used

        def __repr__(self):
            return f"Token({self.value!r}, used={self.used})"


    def revoke_all(user_id):
        return f"revoked {user_id}"


    def rotate(old, password="hunter2"):
        if old.used:
            return revoke_all(42)
        old.used = True
        return Token(old.value + "-next")


    def countdown(n):
        while n:
            yield n
            n -= 1


    def explode():
        raise ValueError("bad token")


    def main():
        t = Token("eyJhb" + "x" * 200)
        rotate(t)
        rotate(t)
        list(countdown(2))
        try:
            explode()
        except ValueError:
            pass


    main()
''')


def run_trace(repo: Path, max_events: int = 5000) -> dict:
    (repo / "app.py").write_text(SCRIPT, encoding="utf-8")
    out = repo / "trace.json"
    subprocess.run(
        [sys.executable, "-m", "fogofwar._trace_boot", str(repo), str(out), str(max_events), "--", "python", "app.py"],
        cwd=repo, check=True,
    )
    return json.loads(out.read_text(encoding="utf-8"))


def test_trace_records_real_values(tmp_path):
    t = run_trace(tmp_path)
    ev = t["events"]
    calls = [e for e in ev if e["kind"] == "call"]
    assert calls[0]["fn"] == "app.py::main"
    rotate_calls = [e for e in calls if e["fn"] == "app.py::rotate"]
    assert len(rotate_calls) == 2
    assert rotate_calls[0]["args"]["password"] == "<redacted>"
    assert rotate_calls[0]["args"]["old"].startswith("Token('eyJhb")
    assert len(rotate_calls[0]["args"]["old"]) <= 80
    assert rotate_calls[0]["parent"] == calls[0]["i"]

    # second rotate sees used=True and calls revoke_all(42)
    revoke = next(e for e in calls if e["fn"] == "app.py::revoke_all")
    assert revoke["args"] == {"user_id": "42"}
    ret = next(e for e in ev if e["kind"] == "return" and e["call"] == revoke["i"])
    assert ret["value"] == "'revoked 42'"

    kinds = {(e["fn"].split("::")[1], e["kind"]) for e in ev}
    assert ("countdown", "yield") in kinds
    assert ("explode", "raise") in kinds
    boom = next(e for e in ev if e["fn"] == "app.py::explode" and e["kind"] == "raise")
    assert boom["value"].startswith("ValueError")

    assert t["functions"]["app.py::rotate"] == 2
    edges = {(e["from"], e["to"]) for e in t["edges"]}
    assert ("app.py::rotate", "app.py::revoke_all") in edges
    assert t["exit_code"] == 0 and not t["truncated"]


def test_trace_caps_events(tmp_path):
    t = run_trace(tmp_path, max_events=5)
    assert t["event_count"] == 5 and t["truncated"]
    assert t["functions"]["app.py::rotate"] == 2  # counts stay complete past the cap
