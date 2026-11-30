import os
import subprocess

from fastapi.testclient import TestClient

from fogofwar import questions, store
from fogofwar.graph import build_graph
from fogofwar.server import create_app
from test_explainer import setup


def test_questions_come_from_the_run(tmp_path):
    fn, idx, trace, _, _ = setup(tmp_path)
    chk = questions.make_check(fn, idx, trace)
    assert chk["available"]
    kinds = [chk["predict"]["kind"]] + [q["kind"] for q in chk["questions"]]
    assert kinds == ["return", "branch", "count"]

    branch = chk["questions"][0]
    right = branch["options"][branch["answer"]]
    # rotate() calls revoke_all only for the used token, Token() only for the fresh one
    if "used=True" in branch["code"]:
        assert right == "revoke_all" and "Token.__init__" in branch["options"]
    else:
        assert right == "Token.__init__" and "revoke_all" in branch["options"]
    assert "Another recorded call" in branch["why"]["text"]

    ret = chk["predict"]
    assert ret["options"][ret["answer"]] in ("returns 'revoked 42'", ) or ret["options"][ret["answer"]].startswith("returns Token(")
    assert len(set(ret["options"])) == len(ret["options"]) >= 2

    pub = questions.public(branch)
    assert "answer" not in pub and "why" not in pub
    ok = questions.grade(chk, branch["qid"], branch["answer"])
    bad = questions.grade(chk, branch["qid"], (branch["answer"] + 1) % len(branch["options"]))
    assert ok["correct"] and not bad["correct"] and bad["answer"] == right


def test_check_clears_fog_only_when_both_right(tmp_path):
    env = {**os.environ, "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@x"}
    fn, idx, trace, _, _ = setup(tmp_path)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "agent\n\nCo-Authored-By: Claude <noreply@anthropic.com>"], cwd=tmp_path, check=True, env=env)
    store.write_json(store.graph_path(tmp_path), build_graph(tmp_path))
    store.write_json(store.traces_dir(tmp_path) / "t1.json", trace)

    c = TestClient(create_app(tmp_path))
    chk = c.get("/api/check", params={"id": "app.py::rotate"}).json()
    assert chk["available"] and "answer" not in chk["questions"][0]
    qs = chk["questions"]
    full = questions.make_check(fn, idx, trace)
    right = {q["qid"]: q["answer"] for q in full["questions"]}

    wrong = {qs[0]["qid"]: (right[qs[0]["qid"]] + 1) % len(qs[0]["options"]), qs[1]["qid"]: right[qs[1]["qid"]]}
    assert c.post("/api/clear", json={"id": "app.py::rotate", "answers": wrong}).json()["cleared"] is False
    r = c.post("/api/answer", json={"id": "app.py::rotate", "qid": qs[0]["qid"], "choice": wrong[qs[0]["qid"]]}).json()
    assert r["correct"] is False and r["why"]["events"]

    res = c.post("/api/clear", json={"id": "app.py::rotate", "answers": right}).json()
    assert res["cleared"] and res["stats"]["fogged_tiles"] < c.get("/api/map").json()["stats"]["tiles"]
    tiles = {t["id"]: t for t in c.get("/api/map").json()["tiles"]}
    assert tiles["app.py::rotate"]["understood"] and not tiles["app.py::rotate"]["fogged"]
    log = (store.answers_path(tmp_path)).read_text(encoding="utf-8").strip().split("\n")
    assert len(log) == 1 and '"correct": false' in log[0]
