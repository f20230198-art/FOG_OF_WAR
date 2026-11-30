import textwrap
from pathlib import Path

from fogofwar import difficulty, questions
from fogofwar.tracer import Recorder
from test_explainer import setup


def fn(src, calls=(), concepts=()):
    src = textwrap.dedent(src).strip("\n")
    return {"id": "m.py::f", "source": src, "start": 1, "end": src.count("\n") + 1,
            "own_lines": list(range(1, src.count("\n") + 2)), "calls": list(calls),
            "concepts": [{"id": c} for c in concepts]}


def test_plain_code_is_simple_and_branchy_code_scores_higher():
    trivial = difficulty.score(fn("""
        def f(x):
            return x + 1
    """))
    assert trivial["tier"] == "simple" and trivial["score"] == 0

    report = difficulty.score(fn("""
        def f(payload):
            days = parse(payload)
            lines = [summarize(d) for d in days]
            best = pick(days)
            if best:
                lines.append(best)
            return lines
    """, calls=["m.py::parse", "m.py::summarize", "m.py::pick"]))
    # comprehension + if = 2 decisions (4 points), 3 callees (3 points)
    assert report["facts"]["decision_points"] == 2 and report["score"] == 7
    assert report["tier"] == "moderate"


def test_elif_ladder_is_not_nesting():
    d = difficulty.score(fn("""
        def f(t):
            if t < 0:
                return "a"
            elif t < 10:
                return "b"
            elif t < 20:
                return "c"
            return "d"
    """))
    assert d["facts"]["nesting"] == 0 and d["facts"]["decision_points"] == 3


def test_risky_concept_makes_it_complex_whatever_the_size():
    d = difficulty.score(fn("""
        def f(pw):
            return hashlib.sha256(pw).hexdigest()
    """, concepts=["hashing"]))
    assert d["risky"] == ["hashing"] and d["tier"] == "complex"


def test_graph_without_difficulty_keeps_two_checks():
    assert difficulty.tier_of({"id": "x"})["checks"] == 2
    assert difficulty.tier_of({"difficulty": {"tier": "trivial"}})["checks"] == 2  # tier from an older scan
    assert sorted(t["checks"] for t in difficulty.TIERS) == [2, 3, 4]


def test_recorder_keeps_locals_but_not_arguments_or_secrets(tmp_path):
    (tmp_path / "mod.py").write_text(textwrap.dedent("""
        def f(a):
            total = a * 2
            api_key = "sk-123"
            _hidden = 1
            return total + 1
    """), encoding="utf-8")
    import importlib.util
    spec = importlib.util.spec_from_file_location("mod_locals_test", tmp_path / "mod.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rec = Recorder(Path(tmp_path))
    rec.start()
    try:
        mod.f(5)
    finally:
        rec.stop()
    ret = next(e for e in rec.events if e["kind"] == "return")
    assert ret["locals"] == {"total": "10", "api_key": "<redacted>"}


def q(kind, n):
    return {"qid": f"{kind}{n}", "kind": kind}


def test_pick_mixes_kinds_and_respects_the_count():
    pool = [q("return", 1), q("return", 2), q("return", 3), q("count", 1), q("value", 1)]
    got = questions._pick(pool, 3, 2, 0)
    assert len(got) == 3 and len({x["kind"] for x in got}) >= 2
    assert questions._pick(pool, 1, 1, 0) == [pool[0]]
    assert questions._pick(pool[:2], 4, 2, 0) == pool[:2]  # fewer than needed: everything there is


def test_check_size_follows_the_tier(tmp_path):
    f, idx, trace, _, _ = setup(tmp_path)
    f = dict(f)
    f["difficulty"] = {"tier": "simple", "score": 1}
    chk = questions.make_check(f, idx, trace)
    assert chk["available"] and len(chk["questions"]) == 2 and chk["needed"] == 2 and not chk["partial"]
    assert chk["tier"]["label"] == "Simple"
    assert chk["predict"] is None  # no separate predict card: every question is a check

    f["difficulty"] = {"tier": "moderate", "score": 7}
    chk = questions.make_check(f, idx, trace)
    assert chk["needed"] == 3 and len(chk["questions"]) == 3 and len({q["kind"] for q in chk["questions"]}) >= 2

    f["difficulty"] = {"tier": "complex", "score": 14}
    chk = questions.make_check(f, idx, trace)
    assert chk["needed"] == 4
    if len(chk["questions"]) < 4:
        assert chk["partial"] and "needs 4 checks" in chk["partial_reason"]
        assert questions.allowed_slips(chk) == 0  # too few questions: no slip either


def test_complex_check_allows_one_slip_only_when_complete():
    full = {"tier": {"slips": 1}, "partial": False}
    assert questions.allowed_slips(full) == 1
    assert questions.allowed_slips({**full, "partial": True}) == 0
    assert questions.allowed_slips({"tier": {"slips": 0}}) == 0


def test_value_question_asks_a_local_and_never_repeats_the_return():
    runs = [
        {"call": {"event": 1, "exit": "return", "value": "'a warm jacket'", "args": {"temp_c": "8"},
                  "locals": {"felt": "8", "tip": "'a warm jacket'"}, "exit_event": 5}, "callees": [], "direct": []},
        {"call": {"event": 9, "exit": "return", "value": "'t-shirt weather'", "args": {"temp_c": "25"},
                  "locals": {"felt": "25", "tip": "'t-shirt weather'"}, "exit_event": 12}, "callees": [], "direct": []},
        {"call": {"event": 20, "exit": "return", "value": "'heavy coat'", "args": {"temp_c": "-5"},
                  "locals": {"felt": "-11.6", "tip": "'heavy coat'"}, "exit_event": 25}, "callees": [], "direct": []},
    ]
    f = {"id": "w.py::clothing_tip", "start": 10,
         "source": "def clothing_tip(temp_c):\n    felt = feels_like(temp_c)\n    tip = 'x'\n    return tip"}
    qs = questions._value_questions(f["id"], f, runs)
    assert [x["prompt"] for x in qs] == ["When clothing_tip reaches its return here, what is felt?"]
    right = qs[0]["options"][qs[0]["answer"]]
    assert right == "8" and {"25", "-11.6"} <= set(qs[0]["options"])
    assert qs[0]["why"]["line"] == 11  # where felt is set
