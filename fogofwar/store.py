"""The `.fog/` folder: where graph, traces and local state live (git-ignored)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

FOG_DIR = ".fog"


def fog_dir(repo: Path) -> Path:
    return repo / FOG_DIR


def graph_path(repo: Path) -> Path:
    return fog_dir(repo) / "graph.json"


def traces_dir(repo: Path) -> Path:
    return fog_dir(repo) / "traces"


def state_path(repo: Path) -> Path:
    return fog_dir(repo) / "state.json"


def ensure_fog_dir(repo: Path) -> Path:
    d = fog_dir(repo)
    (d / "traces").mkdir(parents=True, exist_ok=True)
    return d


def write_json(path: Path, data: Any) -> None:
    """Atomic write so the server never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def ensure_gitignored(repo: Path) -> bool:
    """Add `.fog/` to the repo's .gitignore. Returns True if the file changed."""
    gi = repo / ".gitignore"
    existing = gi.read_text(encoding="utf-8") if gi.exists() else ""
    entries = {line.strip() for line in existing.splitlines()}
    if entries & {".fog", ".fog/", "/.fog", "/.fog/"}:
        return False
    sep = "" if not existing or existing.endswith("\n") else "\n"
    gi.write_text(existing + sep + "\n# Fog of War local data\n.fog/\n", encoding="utf-8")
    return True


def answers_path(repo: Path) -> Path:
    return fog_dir(repo) / "answers.jsonl"


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_state(repo: Path) -> dict:
    state = read_json(state_path(repo), default=None) or {}
    state.setdefault("understood", {})
    return state


def save_state(repo: Path, state: dict) -> None:
    write_json(state_path(repo), state)
