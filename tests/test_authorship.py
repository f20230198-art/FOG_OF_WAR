import subprocess
from pathlib import Path

import pytest

from fogofwar.authorship import detect_agent
from fogofwar.graph import build_graph, debt_stats


@pytest.mark.parametrize("identity,agent", [
    ("Claude <noreply@anthropic.com>", "Claude Code"),
    ("Claude Opus 4.5 <noreply@anthropic.com>", "Claude Code"),
    ("Cursor Agent <cursoragent@cursor.com>", "Cursor"),
    ("Copilot <175728472+Copilot@users.noreply.github.com>", "Copilot"),
    ("copilot-swe-agent[bot] <198982749+Copilot@users.noreply.github.com>", "Copilot"),
    ("chatgpt-codex-connector[bot] <x@users.noreply.github.com>", "Codex"),
    ("devin-ai-integration[bot] <158243242+devin-ai-integration[bot]@users.noreply.github.com>", "Devin"),
    ("Devin Smith <devin@example.com>", None),
    ("Claude Monet <claude@example.com>", None),
    ("Ada Lovelace <ada@example.com>", None),
])
def test_detect_agent(identity, agent):
    assert detect_agent(identity) == agent


def git(repo: Path, *args: str, author: str = "Ada Lovelace <ada@example.com>") -> None:
    name, email = author[:-1].split(" <")
    env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
           "GIT_COMMITTER_NAME": "Ada Lovelace", "GIT_COMMITTER_EMAIL": "ada@example.com"}
    import os
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env={**os.environ, **env})


def test_blame_marks_ai_lines(tmp_path):
    repo = tmp_path
    git(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("def human():\n    return 1\n", encoding="utf-8")
    git(repo, "add", "app.py")
    git(repo, "commit", "-q", "-m", "human code")

    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef refresh(token):\n    if token.used:\n        revoke_all()\n    return token\n")
    git(repo, "commit", "-q", "-am", "add refresh\n\nCo-Authored-By: Claude <noreply@anthropic.com>")

    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef by_bot():\n    return 2\n")
    git(repo, "commit", "-q", "-am", "bot change", author="devin-ai-integration[bot] <1+devin-ai-integration[bot]@users.noreply.github.com>")

    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef by_devin_the_human():\n    return 3\n")
    git(repo, "commit", "-q", "-am", "human named Devin", author="Devin Smith <devin@example.com>")

    with open(repo / "app.py", "a", encoding="utf-8") as f:
        f.write("\n\ndef wip():\n    return 4\n")  # not committed

    g = build_graph(repo)
    fns = {f["name"]: f for f in g["functions"]}
    assert fns["human"]["ai_fraction"] == 0
    assert fns["refresh"]["ai_fraction"] == 1.0
    assert fns["refresh"]["agents"] == {"Claude Code": 4}
    assert fns["by_bot"]["agents"] == {"Devin": 2}
    assert fns["by_devin_the_human"]["ai_fraction"] == 0
    assert fns["wip"]["uncommitted_lines"] == 2 and fns["wip"]["ai_fraction"] == 0
    c = next(c for c in g["commits"].values() if c["summary"] == "add refresh")
    assert c["via"] == "co-author trailer"

    stats = debt_stats(g, {})
    assert stats["fogged_tiles"] == 2
    assert stats["fog_lines"] == 6 and stats["total_lines"] == 12
