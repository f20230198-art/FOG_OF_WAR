import pytest

from fogofwar import hook, learner, mcp_server, store
from fogofwar.graph import build_graph
from tests.test_hook import make_repo

CLAUDE_FN = "def refresh(token):\n    if token.used:\n        revoke_all()\n    return token\n"
CURSOR_FN = "def triple(n):\n    return n * 3\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = make_repo(tmp_path)
    monkeypatch.setenv("FOG_REPO", str(r))
    started = []
    monkeypatch.setattr(hook, "start_rebuild", lambda repo, in_process=False: started.append(in_process))
    return r, started


def test_two_agents_in_one_file_keep_their_own_lines(repo):
    r, started = repo
    with open(r / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\n" + CLAUDE_FN + "\n\n" + CURSOR_FN)
    hook.handle({"tool_name": "Write", "tool_input": {"file_path": str(r / "app.py"), "content": CLAUDE_FN}}, spawn=False)
    msg = mcp_server.report_change("app.py", CURSOR_FN, agent="Cursor")
    assert "Recorded 2 new line fingerprints in app.py as written by Cursor" in msg
    assert started == [True]  # the MCP server rebuilds in a thread, not a detached process
    g = build_graph(r)
    by = {f["name"]: f for f in g["functions"]}
    assert by["refresh"]["agents"] == {"Claude Code": 4}
    assert by["triple"]["agents"] == {"Cursor": 2}
    assert by["human"]["ai_fraction"] == 0.0


def test_report_change_refuses_other_files(repo, tmp_path):
    assert "only tracks Python" in mcp_server.report_change("notes.md", "x")
    assert "outside the repo" in mcp_server.report_change(str(tmp_path / "elsewhere.py"), "x = 1")


def test_get_profile_and_explain_for_me(repo):
    r, _ = repo
    store.write_json(store.graph_path(r), build_graph(r))
    assert "not set up" in mcp_server.get_profile()
    learner.save_profile({"experience": "junior", "strong": [], "weak": [], "new": [], "style": "code-first"})
    p = mcp_server.get_profile()
    assert "Writing code I can follow" in p and "fog-of-war:profile" not in p
    brief = mcp_server.explain_for_me("human")
    assert "    1  def human():" in brief and "No recorded run" in brief
    with pytest.raises(ValueError):
        mcp_server.explain_for_me("nope")
