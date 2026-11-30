"""What-if replay: change one value in a recorded call, run it again, compare.

The trace stores values as short reprs, not the objects themselves, so a call
can be re-run only when every argument was a plain Python literal (numbers,
strings, booleans, None, and lists/tuples/dicts/sets of those) recorded in
full. Re-running code has effects, so a function is eligible only if neither
it nor anything it can call (the static call graph) is tagged with a concept
that touches the outside world: files, processes, network, databases, threads
or dynamic code. The run happens in a separate process with a timeout.

Each what-if runs the function twice: once with the recorded arguments, to
check that the re-run reproduces what was recorded, and once with the change.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

from . import replay

UNSAFE = {
    "filesystem": "reads or writes files", "atomic-writes": "writes files", "subprocess": "runs other programs",
    "git": "runs git", "http-client": "calls HTTP APIs", "websockets": "opens network connections",
    "sockets": "opens network connections", "browser": "opens the browser", "sql": "talks to a database",
    "orm": "talks to a database", "multiprocessing": "starts processes", "threads": "starts threads",
    "dynamic-code": "runs dynamic code", "llm-api": "calls an LLM", "env-config": "reads its configuration",
}
TIMEOUT_S = 15
MAX_REACH = 400


def _literal(v: str) -> bool:
    if "…" in v or v.startswith("<"):
        return False  # truncated by the tracer, or an object repr
    try:
        ast.literal_eval(v)
        return True
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
        return False


def reach(fn_id: str, idx: dict) -> list[str]:
    """`fn_id` and everything it can call in the static call graph."""
    seen = [fn_id]
    todo = [fn_id]
    while todo and len(seen) < MAX_REACH:
        cur = todo.pop()
        for e in idx["callees"].get(cur, []):
            if e["to"] not in seen:
                seen.append(e["to"])
                todo.append(e["to"])
    return seen


def options(fn: dict, idx: dict, call_event: dict) -> dict:
    """Can this call be re-run, and which arguments can be changed?"""
    args = call_event.get("args", {})
    rows = [{"name": k, "value": v, "editable": _literal(v)} for k, v in args.items()]
    reason = None
    if fn["kind"] != "function":
        reason = ("What-if works on module-level functions for now; this is a "
                  f"{'method' if fn['kind'] == 'method' else 'nested function'}.")
    elif fn.get("async"):
        reason = "What-if does not run async functions yet."
    elif any(t["id"] == "generators" for t in fn.get("concepts", [])):
        reason = "What-if does not run generators yet."
    else:
        bad = [r for r in rows if not r["editable"]]
        if bad:
            r = bad[0]
            reason = (f"`{r['name']}` was recorded as {r['value']}, which is not a plain value, "
                      "so this call cannot be rebuilt.")
    if reason is None:
        for fid in reach(fn["id"], idx):
            f = idx["fn"].get(fid)
            for t in (f or {}).get("concepts", []):
                if t["id"] in UNSAFE:
                    who = "It" if fid == fn["id"] else f"`{f['qualname']}`, which it can call,"
                    reason = f"{who} {UNSAFE[t['id']]} (line {t['line']}), so re-running it here is not safe."
                    break
            if reason:
                break
    return {"eligible": reason is None, "reason": reason, "args": rows}


def _root(trace: dict, fn_id: str) -> int | None:
    return next((e["i"] for e in trace["events"] if e["kind"] == "call" and e["fn"] == fn_id), None)


def run(repo: Path, fn: dict, call_event: dict, recorded_exit: dict | None, changes: dict[str, str]) -> dict:
    original = call_event.get("args", {})
    unknown = [k for k in changes if k not in original]
    if unknown:
        raise ValueError(f"no argument named {unknown[0]}")
    for k, v in changes.items():
        if not _literal(v):
            raise ValueError(f"`{k}` must be a plain Python value, like 3, 'text', True, None or [1, 2]")
    new = {**original, **changes}
    req = {"repo": str(repo), "file": fn["file"], "module": fn["module"], "qualname": fn["qualname"],
           "fn": fn["id"], "runs": [{"args": original}, {"args": new}]}
    try:
        proc = subprocess.run([sys.executable, "-m", "fogofwar._whatif_boot"], input=json.dumps(req),
                              capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_S, cwd=repo)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"The re-run took longer than {TIMEOUT_S} s and was stopped.") from e
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")]
    if not lines:
        raise RuntimeError(f"The re-run failed: {(proc.stderr or 'no output').strip()[-300:]}")
    data = json.loads(lines[-1])
    if "error" in data:
        raise RuntimeError(data["error"])

    out = []
    for tr in data["runs"]:
        root = _root(tr, fn["id"])
        if root is None:
            raise RuntimeError("The re-run did not reach the function.")
        r = replay.build_replay(tr, root)
        out.append({"replay": r, "value": r["root"]["value"], "exit": r["root"]["exit"],
                    "lines": tr.get("lines", {}).get(str(root), []), "events": tr["event_count"]})
    base, what = out
    rec_value = recorded_exit.get("value") if recorded_exit else None
    return {
        "changed": {k: {"from": original[k], "to": v} for k, v in changes.items() if original[k] != v},
        "recorded": {"value": rec_value, "exit": recorded_exit["kind"] if recorded_exit else None},
        "reproduced": base["value"] == rec_value and base["exit"] == (recorded_exit or {}).get("kind"),
        "baseline": base,
        "whatif": what,
        "only_whatif_lines": sorted(set(what["lines"]) - set(base["lines"])),
        "only_baseline_lines": sorted(set(base["lines"]) - set(what["lines"])),
    }
