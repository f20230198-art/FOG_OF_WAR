"""Child-process entry for `fog trace`: run a Python command under the Recorder.

Usage: python -m fogofwar._trace_boot <repo> <out.json> <max_events> -- <command...>

Supported commands: `python -m mod ...`, `python script.py ...`, `python -c code`,
`script.py ...`, and any installed console script (pytest, flask, ...).
"""

from __future__ import annotations

import os
import platform
import runpy
import sys
import time
import traceback
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

from .store import write_json
from .tracer import Recorder

PYTHON_NAMES = {"python", "python3", "py", "python.exe", "python3.exe", "py.exe"}


def resolve(cmd: list[str]):
    """Return (runner, sys.argv) for the command."""
    head = cmd[0]
    base = os.path.basename(head).lower()
    if base in PYTHON_NAMES or base.startswith("python3."):
        rest = cmd[1:]
        if not rest:
            raise SystemExit("fog trace: give python something to run (-m module, -c code or a script)")
        if rest[0] == "-m" and len(rest) > 1:
            mod = rest[1]
            return (lambda: runpy.run_module(mod, run_name="__main__", alter_sys=True)), [mod] + rest[2:]
        if rest[0] == "-c" and len(rest) > 1:
            code = rest[1]
            return (lambda: exec(compile(code, "<string>", "exec"), {"__name__": "__main__"})), ["-c"] + rest[2:]
        return _script(rest[0]), rest
    if head.endswith(".py"):
        return _script(head), cmd
    eps = metadata.entry_points(group="console_scripts", name=head)
    for ep in eps:
        return (lambda: sys.exit(ep.load()())), cmd
    raise SystemExit(
        f"fog trace: '{head}' is not a Python command or an installed console script in this environment "
        f"({sys.executable})."
    )


def _script(path: str):
    p = os.path.abspath(path)
    sys.path.insert(0, os.path.dirname(p))
    return lambda: runpy.run_path(p, run_name="__main__")


def main() -> None:
    argv = sys.argv[1:]
    if "--" not in argv:
        raise SystemExit(__doc__)
    sep = argv.index("--")
    repo, out, max_events = argv[:sep]
    cmd = argv[sep + 1:]
    runner, new_argv = resolve(cmd)
    rec = Recorder(Path(repo), int(max_events))
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.perf_counter()
    exit_code = 0
    sys.argv = new_argv
    rec.start()
    try:
        runner()
    except SystemExit as e:
        exit_code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except BaseException:
        traceback.print_exc()
        exit_code = 1
    finally:
        rec.stop()
    from .scanner import file_sha1
    traced_files = sorted({fn.split("::")[0] for fn in rec.calls})
    data = {
        "files": {rel: file_sha1(Path(repo) / rel) for rel in traced_files},
        "version": 1,
        "id": Path(out).stem,
        "command": cmd,
        "cwd": os.getcwd(),
        "python": platform.python_version(),
        "started_at": started,
        "wall_ms": round((time.perf_counter() - t0) * 1000, 1),
        "exit_code": exit_code,
        **rec.result(),
    }
    write_json(Path(out), data)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
