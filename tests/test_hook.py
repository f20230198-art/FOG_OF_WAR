import json
import os
import subprocess
import sys
from pathlib import Path

from fogofwar import edits, hook, store
from fogofwar.graph import build_graph
from tests.test_authorship import git


def fn_by_name(g, name):
    return next(f for f in g["functions"] if f["name"] == name)


def make_repo(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("def human():\n    return 1\n", encoding="utf-8")
    git(repo, "add", "app.py")
    git(repo, "commit", "-q", "-m", "human code")
    store.write_json(store.graph_path(repo), build_graph(repo))
    return repo


NEW = "def refresh(token):\n    if token.used:\n        revoke_all()\n    return token\n"


def test_uncommitted_claude_edit_is_fogged_before_any_commit(tmp_path):
    repo = make_repo(tmp_path)
    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\n" + NEW + "\n\ndef mine():\n    return 2\n")  # the developer adds `mine` by hand
    event = {"tool_name": "Edit", "cwd": str(repo),
             "tool_input": {"file_path": str(repo / "app.py"), "old_string": "x", "new_string": NEW}}
    rec = hook.handle(event, spawn=False)
    assert rec == {"repo": str(repo.resolve()), "file": "app.py", "fingerprints": 4}

    g = build_graph(repo)
    refresh, mine, human = fn_by_name(g, "refresh"), fn_by_name(g, "mine"), fn_by_name(g, "human")
    assert refresh["ai_fraction"] == 1.0 and refresh["agents"] == {"Claude Code": 4}
    assert refresh["agent_uncommitted_lines"] == 4
    assert mine["ai_fraction"] == 0.0 and mine["uncommitted_lines"] == 2   # human's own edit stays lit
    assert human["ai_fraction"] == 0.0


def test_hook_ignores_other_tools_files_and_repos(tmp_path):
    repo = make_repo(tmp_path)
    assert hook.handle({"tool_name": "Bash", "tool_input": {"command": "ls"}}, spawn=False) is None
    assert hook.handle({"tool_name": "Write", "tool_input": {"file_path": str(repo / "README.md"), "content": "x"}},
                       spawn=False) is None
    other = tmp_path / "elsewhere"
    other.mkdir()
    assert hook.handle({"tool_name": "Write", "tool_input": {"file_path": str(other / "a.py"), "content": "x = 1"}},
                       spawn=False) is None
    assert not edits.path(repo).exists()


def test_multiedit_and_write_lines():
    assert edits.written_lines("MultiEdit", {"edits": [{"new_string": "a\nb"}, {"new_string": "c"}]}) == ["a", "b", "c"]
    assert edits.written_lines("Write", {"content": "x\n\ny"}) == ["x", "", "y"]
    assert edits.fingerprint("   ") is None and edits.fingerprint("  x = 1") == edits.fingerprint("x = 1")


def test_rebuild_runs_once_per_burst_and_releases_the_lock(tmp_path):
    repo = make_repo(tmp_path)
    (store.fog_dir(repo) / "rebuild.dirty").touch()
    (repo / "app.py").write_text("def human():\n    return 1\n\n\ndef added():\n    return 3\n", encoding="utf-8")
    assert hook.rebuild(repo)
    g = store.read_json(store.graph_path(repo))
    assert any(f["name"] == "added" for f in g["functions"])
    assert not (store.fog_dir(repo) / "rebuild.lock").exists()
    assert not (store.fog_dir(repo) / "rebuild.dirty").exists()
    # a running rebuild holds a fresh lock: this run leaves it to them
    (store.fog_dir(repo) / "rebuild.lock").write_text(str(os.getpid()))
    assert not hook.rebuild(repo)
    # an empty lock is still being written: also left alone
    (store.fog_dir(repo) / "rebuild.lock").write_text("")
    assert not hook.rebuild(repo)


def test_lock_left_by_a_killed_rebuild_is_taken_over(tmp_path):
    repo = make_repo(tmp_path)
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    (store.fog_dir(repo) / "rebuild.lock").write_text(str(dead.pid))
    (store.fog_dir(repo) / "rebuild.dirty").touch()
    assert hook.rebuild(repo)
    assert not (store.fog_dir(repo) / "rebuild.lock").exists()


def test_background_python_avoids_the_windows_launcher_stub():
    exe = hook.background_python()
    assert Path(exe).is_file()
    if os.name == "nt" and (Path(sys.executable).with_name("pythonw.exe")).is_file():
        assert Path(exe).name.lower() == "pythonw.exe"


def test_fog_hook_command_never_fails_the_tool_call(tmp_path):
    out = subprocess.run([sys.executable, "-m", "fogofwar.cli", "hook"], input="not json",
                         capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == ""
    out = subprocess.run([sys.executable, "-m", "fogofwar.cli", "hook"],
                         input=json.dumps({"tool_name": "Read", "tool_input": {}}), capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == "" and out.stderr == ""
