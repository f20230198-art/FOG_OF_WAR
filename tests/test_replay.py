from fogofwar.replay import MAX_STEPS, build_replay, calls_of, choose_call
from test_tracer import SCRIPT, run_trace


def test_replay_follows_the_real_run(tmp_path):
    t = run_trace(tmp_path)
    calls = calls_of(t, "app.py::rotate")
    assert len(calls) == 2 and all(c["complete"] for c in calls)
    # both calls span 4 events (Token(...) vs revoke_all(42)); ties go to the earliest
    assert choose_call(calls) == calls[0]["event"]
    # replay the second rotate(): it sees a used token and calls revoke_all(42)
    second = calls[1]["event"]

    r = build_replay(t, second)
    assert r["entry"] == "app.py::main"
    assert [n["id"] for n in r["nodes"]] == ["app.py::main", "app.py::rotate", "app.py::revoke_all"]
    assert [n["depth"] for n in r["nodes"]] == [0, 1, 2]
    assert r["edges"] == [
        {"from": "app.py::main", "to": "app.py::rotate", "count": 1},
        {"from": "app.py::rotate", "to": "app.py::revoke_all", "count": 1},
    ]

    kinds = [(s["kind"], s["from"], s["to"]) for s in r["steps"]]
    assert kinds == [
        ("call", "app.py::main", "app.py::rotate"),
        ("call", "app.py::rotate", "app.py::revoke_all"),
        ("return", "app.py::revoke_all", "app.py::rotate"),
        ("return", "app.py::rotate", "app.py::main"),
    ]
    assert r["steps"][1]["args"] == {"user_id": "42"}
    assert r["steps"][2]["value"] == "'revoked 42'"
    assert "used=True" in r["steps"][0]["args"]["old"]

    # the line in rotate() that called revoke_all
    lines = SCRIPT.split("\n")
    call_line = r["steps"][1]["root_line"]
    assert "revoke_all(42)" in lines[call_line - 1]
    assert r["steps"][0]["root_line"] is None
    assert not r["truncated"] and r["root"]["exit"] == "return"


def test_replay_caps_steps(tmp_path):
    t = run_trace(tmp_path)
    main = calls_of(t, "app.py::main")[0]["event"]
    r = build_replay(t, main)
    assert r["entry"] is None and r["nodes"][0] == {"id": "app.py::main", "depth": 0}
    assert len(r["steps"]) <= MAX_STEPS
    assert r["steps"][-1]["kind"] == "return" and r["steps"][-1]["to"] is None
