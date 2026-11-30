"""Record what the code actually did: a `sys.settrace` recorder.

Only frames whose file lives inside the repo are recorded (virtualenvs and
site-packages are skipped). Each recorded call stores its arguments and each
exit stores the returned (or yielded / raised) value, as `repr` truncated to
80 characters. Function ids are `<relpath>::<co_qualname>`, the same ids the
scanner produces, so a trace lines up with the static map.

At most `max_events` events are stored. After that the recorder keeps counting
calls and caller->callee edges (cheap) but stops storing events and values.
"""

from __future__ import annotations

import dis
import os
import re
import reprlib
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from .scanner import EXCLUDED_DIRS

REPR_LIMIT = 80
MAX_LOCALS = 8  # local variables kept per return event
SECRET_NAME_RE = re.compile(r"pass(word|wd|phrase)|secret|api_?key|private_?key|credential", re.I)
_OWN_FILES = {os.path.normcase(os.path.abspath(p))
              for p in (__file__, Path(__file__).with_name("_trace_boot.py"), Path(__file__).with_name("_whatif_boot.py"))}

_repr = reprlib.Repr()
_repr.maxstring = REPR_LIMIT
_repr.maxother = REPR_LIMIT
_repr.maxlist = _repr.maxtuple = _repr.maxset = _repr.maxfrozenset = _repr.maxdeque = 6
_repr.maxdict = 4
_repr.maxlevel = 3

RETURN_OPS = {op for name, op in dis.opmap.items() if name.startswith("RETURN_")}
YIELD_OPS = {dis.opmap[n] for n in ("YIELD_VALUE",) if n in dis.opmap}
RESUME_OP = dis.opmap.get("RESUME")
CO_OPTIMIZED, CO_VARARGS, CO_VARKEYWORDS = 0x01, 0x04, 0x08


def truncate(s: str, limit: int = REPR_LIMIT) -> str:
    return s if len(s) <= limit else s[: limit - 1] + "…"


class Recorder:
    def __init__(self, repo: Path, max_events: int = 5000, line_fns: set[str] | None = None):
        """`line_fns`: function ids whose executed lines are also recorded (what-if runs only;
        normal traces skip line events, which would slow tracing down a lot)."""
        self.root = os.path.abspath(repo)
        self.line_fns = line_fns or set()
        self.lines: dict[int, list[int]] = {}
        self.root_key = os.path.normcase(self.root) + os.sep
        self.max_events = max_events
        self.events: list[dict] = []
        self.calls: Counter = Counter()
        self.edges: Counter = Counter()
        self.dropped_calls = 0
        self._files: dict[str, str | None] = {}
        self._tls = threading.local()
        self._t0 = 0.0
        self._prev_trace = None
        self._prev_thread_trace = None
        self._main_thread = threading.main_thread().ident

    # ------------------------------------------------------------ helpers
    def _rel(self, filename: str) -> str | None:
        try:
            return self._files[filename]
        except KeyError:
            pass
        rel = None
        if not filename.startswith("<"):
            absf = os.path.abspath(filename)
            key = os.path.normcase(absf)
            if key.startswith(self.root_key) and key not in _OWN_FILES:
                relp = Path(os.path.relpath(absf, self.root)).as_posix()
                parts = relp.split("/")
                if not any(p in EXCLUDED_DIRS or p.endswith(".egg-info") for p in parts[:-1]):
                    rel = relp
        self._files[filename] = rel
        return rel

    def _stack(self) -> list:
        st = getattr(self._tls, "stack", None)
        if st is None:
            st = self._tls.stack = []
        return st

    def _safe_repr(self, value, name: str | None = None) -> str:
        if name and SECRET_NAME_RE.search(name):
            return "<redacted>"
        self._tls.busy = True
        try:
            return truncate(_repr.repr(value))
        except Exception as e:  # a broken __repr__ in user code
            return f"<repr failed: {type(e).__name__}>"
        finally:
            self._tls.busy = False

    def _args(self, frame) -> dict[str, str]:
        code = frame.f_code
        n = code.co_argcount + code.co_kwonlyargcount
        names = list(code.co_varnames[:n])
        if code.co_flags & CO_VARARGS:
            names.append(code.co_varnames[n])
            n += 1
        if code.co_flags & CO_VARKEYWORDS:
            names.append(code.co_varnames[n])
        loc = frame.f_locals
        return {nm: self._safe_repr(loc[nm], nm) for nm in names if nm in loc}

    def _now(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 3)

    # ------------------------------------------------------------ trace functions
    def _global(self, frame, event, arg):
        if event != "call" or getattr(self._tls, "busy", False):
            return None
        code = frame.f_code
        if code.co_name.startswith("<") or not code.co_flags & CO_OPTIMIZED:
            return None  # module/class bodies, lambdas, comprehensions: not map tiles
        rel = self._rel(code.co_filename)
        if rel is None:
            return None
        fn = f"{rel}::{code.co_qualname}"
        stack = self._stack()
        parent = stack[-1] if stack else None
        self.calls[fn] += 1
        if parent is not None:
            self.edges[(parent[1], fn)] += 1
        idx = None
        if len(self.events) < self.max_events:
            idx = len(self.events)
            ev = {
                "i": idx, "kind": "call", "fn": fn, "line": code.co_firstlineno,
                "depth": len(stack), "t": self._now(), "args": self._args(frame),
            }
            if parent is not None:
                if parent[0] is not None:
                    ev["parent"] = parent[0]
                if frame.f_back is parent[2]:
                    ev["call_line"] = frame.f_back.f_lineno
            tid = threading.get_ident()
            if tid != self._main_thread:
                ev["thread"] = threading.current_thread().name
            self.events.append(ev)
        else:
            self.dropped_calls += 1
        stack.append([idx, fn, frame, None])
        if fn in self.line_fns and idx is not None:
            self.lines[idx] = []
            frame.f_trace_lines = True
        else:
            frame.f_trace_lines = False
        return self._local

    def _local(self, frame, event, arg):
        stack = self._stack()
        if not stack or stack[-1][2] is not frame:
            return self._local
        if event == "exception":
            stack[-1][3] = arg
            return self._local
        if event == "line":
            seen = self.lines.get(stack[-1][0])
            if seen is not None and (not seen or seen[-1] != frame.f_lineno):
                seen.append(frame.f_lineno)
            return self._local
        if event != "return":
            return self._local
        idx, fn, _, exc = stack.pop()
        if idx is None or len(self.events) >= self.max_events:
            return self._local
        kind = self._exit_kind(frame, exc)
        ev = {"i": len(self.events), "kind": kind, "fn": fn, "call": idx, "depth": len(stack), "t": self._now()}
        if threading.get_ident() != self._main_thread:
            ev["thread"] = threading.current_thread().name
        if kind == "raise" and exc is not None:
            etype, evalue, _ = exc
            ev["value"] = truncate(f"{etype.__name__}: {self._safe_repr(evalue)}")
        else:
            ev["value"] = self._safe_repr(arg)
            if kind == "return":
                loc = self._locals(frame)
                if loc:
                    ev["locals"] = loc
        self.events.append(ev)
        return self._local

    def _locals(self, frame) -> dict[str, str]:
        """The function's own variables (not its arguments) as the call returns, for questions
        like "what is `best` when report returns?". Small reprs only; secret-looking names redacted."""
        code = frame.f_code
        n = code.co_argcount + code.co_kwonlyargcount
        n += bool(code.co_flags & CO_VARARGS) + bool(code.co_flags & CO_VARKEYWORDS)
        loc = frame.f_locals
        out = {}
        for name in code.co_varnames[n:]:
            if name.startswith("_") or name not in loc or len(out) >= MAX_LOCALS:
                continue
            out[name] = self._safe_repr(loc[name], name)
        return out

    @staticmethod
    def _exit_kind(frame, exc) -> str:
        """A 'return' trace event fires for returns, yields and exceptions; the
        instruction at f_lasti tells them apart."""
        code, i = frame.f_code.co_code, frame.f_lasti
        op = code[i] if 0 <= i < len(code) else None
        if op in RETURN_OPS:
            return "return"
        # 3.11/3.12 stop on YIELD_VALUE; 3.13+ report the RESUME right after it
        if op in YIELD_OPS or (op == RESUME_OP and i >= 2 and code[i - 2] in YIELD_OPS):
            return "yield"
        return "raise" if exc is not None else "return"

    # ------------------------------------------------------------ control
    def start(self) -> None:
        self._t0 = time.perf_counter()
        self._prev_trace = sys.gettrace()
        self._prev_thread_trace = threading.gettrace()
        threading.settrace(self._global)
        sys.settrace(self._global)

    def stop(self) -> None:
        sys.settrace(self._prev_trace)
        threading.settrace(self._prev_thread_trace)  # type: ignore[arg-type]

    def result(self) -> dict:
        return {
            "max_events": self.max_events,
            "event_count": len(self.events),
            "truncated": self.dropped_calls > 0,
            "dropped_calls": self.dropped_calls,
            "duration_ms": self._now(),
            "events": self.events,
            "functions": dict(self.calls.most_common()),
            "edges": [{"from": a, "to": b, "count": c} for (a, b), c in self.edges.most_common()],
            **({"lines": {str(k): v for k, v in self.lines.items()}} if self.line_fns else {}),
        }
