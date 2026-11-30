"""Child process for what-if replay: call one function again, under the tracer.

Reads a JSON request on stdin:
  {"repo": ..., "file": "pkg/mod.py", "module": "pkg.mod", "qualname": "f",
   "fn": "pkg/mod.py::f", "runs": [{"args": {"name": "<python literal>"}}, ...]}
and prints {"runs": [...]} (or {"error": ...}) as JSON on stdout. Each run is
a small trace: the call and return events, plus the lines the function ran.
Arguments are Python literals only (ast.literal_eval), never evaluated code.
"""

from __future__ import annotations

import ast
import contextlib
import importlib
import inspect
import io
import json
import sys
from pathlib import Path

from .tracer import Recorder


def import_root(repo: Path, file: str, module: str) -> Path:
    """The sys.path entry from which `module` imports as `file` (handles src/ layouts)."""
    parts = Path(file).with_suffix("").parts
    depth = len(module.split("."))
    if parts[-1] == "__init__":
        depth += 1
    return repo.joinpath(*parts[: len(parts) - depth]) if len(parts) > depth else repo


def main() -> None:
    req = json.loads(sys.stdin.read())
    repo = Path(req["repo"])
    sys.path.insert(0, str(import_root(repo, req["file"], req["module"])))
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            mod = importlib.import_module(req["module"])
        obj = mod
        for part in req["qualname"].split("."):
            obj = getattr(obj, part)
        sig = inspect.signature(obj)
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"could not load {req['qualname']}: {type(e).__name__}: {e}"}))
        return
    if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in sig.parameters.values()):
        print(json.dumps({"error": "functions with *args or **kwargs are not supported by what-if yet"}))
        return

    runs = []
    for run in req["runs"]:
        kwargs = {k: ast.literal_eval(v) for k, v in run["args"].items()}
        rec = Recorder(repo, 2000, line_fns={req["fn"]})
        error = None
        with contextlib.redirect_stdout(out):
            rec.start()
            try:
                obj(**kwargs)
            except Exception as e:  # noqa: BLE001 - a raise is a valid outcome; the trace records it
                error = f"{type(e).__name__}: {e}"[:200]
            finally:
                rec.stop()
        runs.append({**rec.result(), "error": error})
    print(json.dumps({"runs": runs, "stdout": out.getvalue()[-2000:]}))


if __name__ == "__main__":
    main()
