"""Claude Code integration: the PostToolUse hook and the terminal check used by /fog.

`fog hook` runs after every Edit, Write or MultiEdit. It must be fast and must
never get in the way, so it only records which lines Claude wrote (edits.py)
and starts a background rebuild of the map, then exits 0 with no output. A
burst of edits produces one rebuild: the rebuild holds a lock file and repeats
while a "dirty" marker keeps reappearing.

The check commands (`fog status`, `fog check`, `fog answer`, `fog clear`) call
the same endpoints the web app uses, in-process, so grading, the learner model
and the CLAUDE.md refresh behave exactly as they do in the browser.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import edits, store

EDIT_TOOLS = {"Edit", "Write", "MultiEdit"}
LOCK_STALE_S = 300


def find_repo(start: Path) -> Path | None:
    """The nearest folder above `start` that has a Fog of War map."""
    for d in [start, *start.parents]:
        if store.graph_path(d).is_file():
            return d
    return None


def handle(event: dict, *, spawn: bool = True) -> dict | None:
    """Process one PostToolUse event. Returns what was recorded, or None if it was not ours."""
    tool = event.get("tool_name")
    if tool not in EDIT_TOOLS:
        return None
    ti = event.get("tool_input") or {}
    fp = ti.get("file_path")
    if not fp or not str(fp).endswith(".py"):
        return None
    p = Path(fp)
    if not p.is_absolute():
        p = Path(event.get("cwd") or ".") / p
    p = p.resolve()
    repo = find_repo(p.parent)
    if repo is None:
        return None  # not a repo with `fog init`: stay out of the way
    rel = p.relative_to(repo).as_posix()
    added = edits.record(repo, rel, edits.written_lines(tool, ti))
    if spawn:
        start_rebuild(repo)
    return {"repo": str(repo), "file": rel, "fingerprints": added}


def start_rebuild(repo: Path, in_process: bool = False) -> None:
    """Rebuild the map in the background so the agent is never kept waiting. A hook exits at once,
    so it uses a detached process; a long-lived server (MCP) uses a thread, because MCP clients
    kill the server's whole process tree when the session ends."""
    store.fog_dir(repo).mkdir(parents=True, exist_ok=True)
    (store.fog_dir(repo) / "rebuild.dirty").touch()
    if in_process:
        import threading
        threading.Thread(target=rebuild, args=(repo,), daemon=True, name="fog-rebuild").start()
        return
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "cwd": str(repo), "close_fds": True}
    cmd = [background_python(), "-m", "fogofwar.cli", "_rebuild", str(repo)]
    if os.name != "nt":
        subprocess.Popen(cmd, start_new_session=True, **kw)
        return
    detached = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED, NEW_PROCESS_GROUP, NO_WINDOW
    try:
        # MCP clients run their server inside a Windows job that is killed when the session ends;
        # break away from it so the rebuild still finishes
        subprocess.Popen(cmd, creationflags=detached | 0x01000000, **kw)  # CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        subprocess.Popen(cmd, creationflags=detached, **kw)  # the job does not allow breaking away


def background_python() -> str:
    """The interpreter for a detached rebuild. On Windows a venv's python.exe (and the Microsoft Store
    python.exe) is a launcher stub; detached, the real interpreter behind it is killed as soon as the
    hook exits, leaving a stale lock and no rebuild. pythonw.exe sits next to it and survives."""
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "python.exe":
        w = exe.with_name("pythonw.exe")
        if w.is_file():
            return str(w)
    return str(exe)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)  # signal 0 only checks; never call this on Windows, where it terminates
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_is_stale(lock: Path) -> bool:
    """Stale when it is old, or when the rebuild that wrote it is no longer running (it was killed
    before it could remove the lock). An empty lock is one being written right now: not stale."""
    if time.time() - lock.stat().st_mtime >= LOCK_STALE_S:
        return True
    try:
        pid = int(lock.read_text().strip() or 0)
    except (OSError, ValueError):
        return False
    return pid > 0 and not _pid_alive(pid)


def rebuild(repo: Path) -> bool:
    """Rebuild until no new edit arrived meanwhile. Returns False if another rebuild owns the lock."""
    from .graph import build_graph

    d = store.fog_dir(repo)
    lock, dirty = d / "rebuild.lock", d / "rebuild.dirty"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if not _lock_is_stale(lock):
                return False  # the running rebuild will see the dirty marker
            lock.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, str(os.getpid()).encode())
        while dirty.exists():
            dirty.unlink(missing_ok=True)
            time.sleep(1.0)  # let a burst of edits land first
            store.write_json(store.graph_path(repo), build_graph(repo))
        return True
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)


def main_hook() -> int:
    """Entry for `fog hook`: never fails the tool call, whatever happens."""
    try:
        event = json.loads(sys.stdin.read() or "{}")
        handle(event)
    except Exception as e:  # noqa: BLE001 - a hook must not break Claude's edit
        print(f"fog hook: {type(e).__name__}: {e}", file=sys.stderr)
    return 0


# ------------------------------------------------------------------ terminal check (/fog)

def client(repo: Path):
    import logging

    from fastapi.testclient import TestClient
    logging.getLogger("httpx").setLevel(logging.WARNING)  # in-process calls; MCP keeps stderr for real problems

    from .server import create_app
    return TestClient(create_app(repo))


def _ok(r) -> dict:
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text
        raise SystemExit(f"fog: {detail}")
    return r.json()


def status(repo: Path, limit: int = 10) -> dict:
    c = client(repo)
    m = _ok(c.get("/api/map"))
    g = store.read_json(store.graph_path(repo))
    by_id = {f["id"]: f for f in g["functions"]}
    fogged = [t for t in m["tiles"] if t["fogged"]]

    def key(t):
        f = by_id[t["id"]]
        return (-f.get("agent_uncommitted_lines", 0), -(t.get("last_time") or 0), -t["lines"])

    rows = []
    for t in sorted(fogged, key=key)[:limit]:
        f = by_id[t["id"]]
        rows.append({"id": t["id"], "file": t["file"], "qualname": t["qualname"], "line": t["lineno"],
                     "lines": t["lines"], "ai_fraction": t["ai_fraction"],
                     "just_written": f.get("agent_uncommitted_lines", 0) > 0,
                     "concepts": sorted({x["id"] for x in f.get("concepts", [])}),
                     "recorded_calls": t["traced_calls"]})
    return {"repo": m["repo"]["name"], "stats": m["stats"], "fogged": rows, "fogged_total": len(fogged),
            "map": "http://localhost:4242" + (f"/?tile={rows[0]['id']}" if rows else "")}


def check(repo: Path, tile: str, round: int = 0) -> dict:
    from urllib.parse import quote
    return _ok(client(repo).get(f"/api/check?id={quote(tile, safe='')}&round={round}"))


def answer(repo: Path, tile: str, qid: str, choice: int, round: int = 0) -> dict:
    return _ok(client(repo).post("/api/answer", json={"id": tile, "qid": qid, "choice": choice, "round": round}))


def clear(repo: Path, tile: str, answers: dict[str, int], round: int = 0) -> dict:
    return _ok(client(repo).post("/api/clear", json={"id": tile, "answers": answers, "round": round}))
