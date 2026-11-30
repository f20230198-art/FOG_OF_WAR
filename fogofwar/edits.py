"""Edits an agent made that are not committed yet.

git blame only knows a line was written by an agent once it is committed with
a co-author trailer. Until then the line is just "uncommitted", so a change
Claude Code made a minute ago would stay lit. The Claude Code hook (`fog hook`)
records a fingerprint of every line the agent wrote; authorship then counts an
uncommitted line as the agent's when its text matches one of them. Matching on
text, not line numbers, keeps working when later edits shift the file. Once
the change is committed, blame and the trailer take over.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from . import store

MAX_LINES_PER_FILE = 20000


def path(repo: Path) -> Path:
    return store.fog_dir(repo) / "agent_edits.json"


def fingerprint(line: str) -> str | None:
    s = line.strip()
    if not s:
        return None  # blank lines carry no authorship
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]


def written_lines(tool: str, tool_input: dict) -> list[str]:
    """The lines an Edit / MultiEdit / Write call put into the file."""
    if tool == "Write":
        return str(tool_input.get("content", "")).split("\n")
    if tool == "Edit":
        return str(tool_input.get("new_string", "")).split("\n")
    if tool == "MultiEdit":
        return [ln for e in tool_input.get("edits", []) for ln in str(e.get("new_string", "")).split("\n")]
    return []


def record(repo: Path, rel: str, lines: list[str], agent: str = "Claude Code") -> int:
    """Remember the agent's lines for one file. Returns how many new fingerprints were added."""
    data = store.read_json(path(repo), {}) or {}
    by_line = _by_line(data.get(rel) or {})
    new = [fp for fp in dict.fromkeys(fingerprint(ln) for ln in lines) if fp and fp not in by_line]
    for fp in new:
        by_line[fp] = agent  # who wrote it first keeps it; a later agent does not take it over
    keep = list(by_line.items())[-MAX_LINES_PER_FILE:]
    data[rel] = {"lines": dict(keep), "at": int(time.time())}
    store.write_json(path(repo), data)
    return len(new)


def _by_line(entry: dict) -> dict[str, str]:
    lines = entry.get("lines", {})
    if isinstance(lines, list):  # older format: one agent for the whole file
        return {fp: entry.get("agent", "Claude Code") for fp in lines}
    return dict(lines)


def load(repo: Path) -> dict[str, dict]:
    """{file: {"lines": {fingerprint: agent}, "at": time}}"""
    data = store.read_json(path(repo), {}) or {}
    return {rel: {"lines": _by_line(e), "at": e.get("at")} for rel, e in data.items()}
