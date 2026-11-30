import pytest

from fogofwar import explainer
from fogofwar.scanner import scan
from test_tracer import run_trace


def setup(tmp_path):
    trace = run_trace(tmp_path)
    trace["id"] = "t1"
    trace["command"] = ["python", "app.py"]
    g = scan(tmp_path)
    callers, callees = {}, {}
    for e in g["edges"]:
        callers.setdefault(e["to"], []).append(e)
        callees.setdefault(e["from"], []).append(e)
    idx = {"fn": {f["id"]: f for f in g["functions"]}, "callers": callers, "callees": callees}
    fn = idx["fn"]["app.py::rotate"]
    second = [e["i"] for e in trace["events"] if e["kind"] == "call" and e["fn"] == fn["id"]][1]
    ctx = explainer.build_context(fn, idx, trace, second)
    return fn, idx, trace, second, ctx


def line_of(fn, needle):
    for k, text in enumerate(fn["source"].split("\n")):
        if needle in text:
            return fn["start"] + k
    raise AssertionError(needle)


def good(fn, ctx, call):
    revoke = next(i for i, e in ctx["events"].items() if e["kind"] == "call" and e["fn"].endswith("revoke_all"))
    ret = next(i for i, e in ctx["events"].items() if e["kind"] == "return" and e["fn"].endswith("revoke_all"))
    return {
        "summary": "Rotates a token, or revokes everything when a used token comes back.",
        "steps": [{
            "title": "Reuse check",
            "text": f"On line {line_of(fn, 'if old.used')} it checks `old.used`; here it was True.",
            "lines": [line_of(fn, "if old.used"), line_of(fn, "revoke_all(42)")],
            "code": "return revoke_all(42)",
            "events": [call, revoke],
            "values": [{"event": revoke, "value": "42"}, {"event": ret, "value": "'revoked 42'"}],
        }],
        "example": {"text": "The second call got a used token.", "events": [call, ret],
                    "values": [{"event": call, "value": "used=True"}]},
    }


def test_context_shows_real_lines_and_events(tmp_path):
    fn, _, _, call, ctx = setup(tmp_path)
    assert f"[event {call}] call rotate(" in ctx["prompt"]
    assert "password=<redacted>" in ctx["prompt"]
    assert f"{line_of(fn, 'revoke_all(42)')} |" in ctx["prompt"]
    assert ctx["call_event"] == call and ctx["has_run"]


def test_verify_accepts_grounded_answer(tmp_path):
    fn, _, _, call, ctx = setup(tmp_path)
    problems, report = explainer.verify(good(fn, ctx, call), ctx)
    assert problems == [] and report["checked"] == 10


def test_verify_catches_every_kind_of_bad_citation(tmp_path):
    fn, _, _, call, ctx = setup(tmp_path)
    bad = good(fn, ctx, call)
    st = bad["steps"][0]
    st["lines"] = [fn["start"], 999]
    st["code"] = "return revoke_all(42)"           # not on the cited lines any more
    st["events"] = [call, 99999]
    st["values"] = [{"event": call, "value": "used=False and then some"}]
    st["text"] = "See line 5000 and event 77777."
    problems, report = explainer.verify(bad, ctx)
    text = "\n".join(problems)
    assert "line 999 is outside" in text
    assert "is not on the cited lines" in text
    assert "event 99999 is not part" in text
    assert "does not appear in event" in text
    assert "mentions line 5000" in text and "mentions event 77777" in text
    assert list(report["bad_steps"]) == [1]


def test_explain_regenerates_then_drops(tmp_path, monkeypatch):
    fn, idx, trace, call, ctx = setup(tmp_path)
    ok = good(fn, ctx, call)
    broken = {**ok, "steps": ok["steps"] + [{**ok["steps"][0], "title": "Made up", "lines": [999]}]}
    replies = [broken, ok]
    seen = []

    def fake_generate(prompt):
        seen.append(prompt)
        return replies.pop(0), {"input_tokens": 10, "output_tokens": 5, "model": "test", "backend": "fake"}

    monkeypatch.setattr(explainer, "_generate", fake_generate)
    out = explainer.explain(fn, idx, trace, call)
    assert out["verification"]["attempts"] == 2 and out["verification"]["dropped"] == []
    assert "line 999 is outside" in seen[1] and "<previous_answer>" in seen[1]  # failures were sent back
    assert len(out["explanation"]["steps"]) == 1

    replies[:] = [broken, broken, broken]
    out = explainer.explain(fn, idx, trace, call)
    assert out["verification"]["attempts"] == 3
    assert [s["title"] for s in out["explanation"]["steps"]] == ["Reuse check"]
    assert out["verification"]["dropped"][0].startswith("step 2 (Made up)")



def test_backends_fall_through_in_order(monkeypatch):
    from fogofwar import llm

    class Broken(llm.Backend):
        name, label = "broken", "a broken backend"
        def available(self): return True
        def generate(self, system, prompt, schema): raise llm.BackendError("usage limit reached")

    class Works(llm.Backend):
        name, label = "works", "a working backend"
        def available(self): return True
        def generate(self, system, prompt, schema): return {"ok": True}, {"input_tokens": 1, "output_tokens": 1, "model": "m"}

    monkeypatch.setattr(llm, "ALL", [Broken(), Works()])
    data, usage = explainer._generate("p")
    assert data == {"ok": True} and usage["backend"] == "works"
    monkeypatch.setattr(llm, "ALL", [Broken()])
    with pytest.raises(explainer.ExplainError, match="usage limit reached"):
        explainer._generate("p")
    monkeypatch.setattr(llm, "ALL", [])
    with pytest.raises(explainer.ExplainError, match="Claude Code"):
        explainer._generate("p")
