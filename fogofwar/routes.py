"""Routes: where the code starts, and how each function is reached from there.

A map of loose tiles gives no place to begin. This module finds the entry
points (console scripts and `main`, web routes, agent tools, and functions
that nothing else calls) and, for each one, the call tree below it in the
order the code calls things. For one function it finds the shortest call path
from an entry point down to it, and the commit that first wrote it.

Everything comes from the static call graph and git blame already in
graph.json: no LLM, no guessing.
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path

try:
    import tomllib
except ImportError:  # pragma: no cover - Python < 3.11
    tomllib = None

WEB_RE = re.compile(r"^\w+\.(get|post|put|patch|delete|route|websocket|api_route)\((.*)\)$")
TOOL_RE = re.compile(r"^\w+\.(tool|resource|prompt)\b")
CMD_RE = re.compile(r"^(\w+\.)?(command|group)\b|^click\.|^typer\.")
TREE_LIMIT = 160  # nodes per route outline
KIND_ORDER = {"command": 0, "web": 1, "tool": 2, "root": 3}


def is_test(f: dict) -> bool:
    p = f["file"]
    name = p.rsplit("/", 1)[-1]
    return (p.startswith(("tests/", "test/")) or "/tests/" in p or name.startswith("test_")
            or name == "conftest.py" or f["name"].startswith("test_"))


def console_scripts(repo: Path) -> dict[tuple[str, str], str]:
    """(module, qualname) -> script name, from pyproject.toml [project.scripts]."""
    if tomllib is None:
        return {}
    try:
        data = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for name, target in (data.get("project", {}).get("scripts") or {}).items():
        mod, _, fn = str(target).partition(":")
        if fn:
            out[(mod.strip(), fn.strip())] = name
    return out


def _adjacency(g: dict) -> tuple[dict, dict, dict]:
    fns = {f["id"]: f for f in g["functions"]}
    callees: dict[str, list[tuple[int, str]]] = {}
    callers: dict[str, set[str]] = {}
    for e in g["edges"]:
        if e["from"] in fns and e["to"] in fns and e["from"] != e["to"]:
            callees.setdefault(e["from"], []).append((min(e["lines"]) if e["lines"] else 0, e["to"]))
            callers.setdefault(e["to"], set()).add(e["from"])
    for k in callees:
        callees[k].sort()
    return fns, callees, callers


def _classify(f: dict, scripts: dict, has_callers: bool) -> tuple[str, str] | None:
    """(kind, label) when `f` is an entry point, else None."""
    for d in f.get("decorators", []):
        m = WEB_RE.match(d)
        if m:
            path = m.group(2).split(",")[0].strip().strip("'\"") or "/"
            verb = m.group(1).upper() if m.group(1) not in ("route", "api_route") else "ROUTE"
            return "web", f"{verb} {path}"
        if TOOL_RE.match(d):
            return "tool", f"tool: {f['name']}"
        if CMD_RE.match(d):
            return "command", f"command: {f['name']}"
    script = scripts.get((f["module"], f["qualname"]))
    if script:
        return "command", f"{script} (command line)"
    if has_callers:
        return None
    if f["name"] == "main" and f["kind"] == "function":
        mod = f["module"]
        if mod.endswith(".__main__"):
            return "command", f"python -m {mod[:-9]}"
        return "command", f"python -m {mod}" if "." in mod else f"python {f['file']}"
    return "root", f["qualname"].replace(".<locals>.", " › ")


def _tree(start: str, callees: dict, fns: dict, fogged) -> tuple[list[dict], int, int]:
    """Depth-first outline from `start`, in call order. A function already shown
    appears again only as a reference (seen=True), so the outline stays finite."""
    out: list[dict] = []
    seen: set[str] = set()

    def walk(nid: str, depth: int, line: int | None, parent: str | None) -> None:
        if len(out) >= TREE_LIMIT:
            return
        f = fns[nid]
        node = {"id": nid, "name": f["qualname"].replace(".<locals>.", " › "), "file": f["file"],
                "depth": depth, "line": line, "parent": parent, "fogged": fogged(f), "seen": nid in seen}
        out.append(node)
        if nid in seen:
            return
        seen.add(nid)
        for ln, child in callees.get(nid, []):
            if not is_test(fns[child]):
                walk(child, depth + 1, ln, nid)

    walk(start, 0, None, None)
    reach = len(seen)
    fog = sum(1 for n in out if not n["seen"] and n["fogged"])
    return out, reach, fog


def tree_for(g: dict, start: str, fogged) -> list[dict]:
    fns, callees, _ = _adjacency(g)
    return _tree(start, callees, fns, fogged)[0] if start in fns else []


def entries(g: dict, repo: Path, fogged) -> list[dict]:
    """Every entry point with its route outline, most useful first."""
    fns, callees, callers = _adjacency(g)
    scripts = console_scripts(repo)
    found = []
    for f in g["functions"]:
        if is_test(f):
            continue
        has_callers = any(not is_test(fns[c]) for c in callers.get(f["id"], ()))
        c = _classify(f, scripts, has_callers)
        if c is None:
            continue
        kind, label = c
        tree, reach, fog = _tree(f["id"], callees, fns, fogged)
        if kind == "root" and reach < 3:
            continue  # a lone uncalled helper or an override called dynamically: not a place to start
        found.append({"id": f["id"], "kind": kind, "label": label, "file": f["file"], "line": f["lineno"],
                      "doc": f.get("doc"), "reach": reach, "fogged": fog, "tree": tree})
    found.sort(key=lambda e: (KIND_ORDER[e["kind"]], -e["reach"] if e["kind"] in ("command", "root") else 0,
                              e["file"], e["line"]))
    return found


def path_to(g: dict, repo: Path, target: str, prefer: str | None = None) -> list[str]:
    """Shortest call path from an entry point down to `target` (entry first), or []
    when no entry point reaches it (called dynamically, or only from tests).
    `prefer` is the route the reader has open: when it reaches `target`, the path
    starts there, so the panel agrees with the outline beside it."""
    fns, callees, callers = _adjacency(g)
    if target not in fns:
        return []
    scripts = console_scripts(repo)

    def entry_rank(nid: str) -> int | None:
        f = fns[nid]
        has_callers = any(not is_test(fns[c]) for c in callers.get(nid, ()))
        c = _classify(f, scripts, has_callers)
        return KIND_ORDER[c[0]] if c else None

    prev: dict[str, str | None] = {target: None}
    q = deque([target])
    best: tuple[int, int, str] | None = None  # (kind rank, distance, entry)
    dist = {target: 0}
    while q:
        nid = q.popleft()
        if nid == prefer:
            best = (-1, dist[nid], nid)
            break
        if best and dist[nid] > best[1] and prefer is None:
            break
        r = entry_rank(nid)
        if r is not None and (best is None or (r, dist[nid]) < best[:2]):
            best = (r, dist[nid], nid)
        for c in sorted(callers.get(nid, ())):
            if c not in prev and not is_test(fns[c]):
                prev[c] = nid
                dist[c] = dist[nid] + 1
                q.append(c)
    if best is None or (best[2] == target and best[0] == KIND_ORDER["root"] and prefer != target):
        return []  # nothing reaches it statically: dispatched dynamically (an override, a callback) or test-only
    path, cur = [], best[2]
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    return path


def origin(f: dict, commits: dict) -> dict | None:
    """The commit that first wrote any line of this function still in it."""
    shas = {r[2] for r in f.get("blame", [])}
    known = [commits[s] for s in shas if s in commits and commits[s].get("time")]
    if not known:
        return None
    c = min(known, key=lambda c: c["time"])
    lines = sum(r[1] - r[0] + 1 for r in f.get("blame", []) if r[2] == c["sha"])
    return {**{k: c.get(k) for k in ("sha", "short", "summary", "author", "time", "ai", "agent")}, "lines": lines}
