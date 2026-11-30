import os
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from fogofwar import store
from fogofwar.graph import build_graph
from fogofwar.server import create_app


def commit(repo: Path, msg: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.com",
           "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "ada@example.com"}
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, check=True, env=env)


def test_map_tile_and_reveal(tmp_path):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    (tmp_path / "app.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    commit(tmp_path, "human")
    with open(tmp_path / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef refresh():\n    x = helper()\n    return x + 1\n")
    commit(tmp_path, "agent change\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    store.write_json(store.graph_path(tmp_path), build_graph(tmp_path))

    c = TestClient(create_app(tmp_path))
    m = c.get("/api/map").json()
    tiles = {t["name"]: t for t in m["tiles"]}
    assert tiles["refresh"]["fogged"] and not tiles["helper"]["fogged"]
    assert m["stats"]["fogged_tiles"] == 1
    assert m["recent_ai_commits"][0]["summary"] == "agent change"

    t = c.get("/api/tile", params={"id": "app.py::refresh"}).json()
    assert t["source"].startswith("def refresh():")
    assert [x["id"] for x in t["callees"]] == ["app.py::helper"]
    h = c.get("/api/tile", params={"id": "app.py::helper"}).json()
    assert [x["id"] for x in h["callers"]] == ["app.py::refresh"]

    r = c.post("/api/understood", json={"id": "app.py::refresh"}).json()
    assert r["stats"]["fogged_tiles"] == 0 and r["stats"]["debt"] == 0
    assert not c.get("/api/tile", params={"id": "app.py::refresh"}).json()["fogged"]
    c.delete("/api/understood", params={"id": "app.py::refresh"})
    assert c.get("/api/map").json()["stats"]["fogged_tiles"] == 1

    assert c.get("/api/tile", params={"id": "nope"}).status_code == 404
    assert c.get("/api/traces/..%2Fgraph").status_code in (400, 404)
