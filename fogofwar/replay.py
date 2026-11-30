"""Turn one recorded call into a replay: the ordered steps a dot follows.

A replay starts at a single `call` event of a function and runs until that call
exits (return / yield / raise), covering everything it called in between. Every
step carries the real values from the trace: arguments on the way in, the
returned / yielded / raised value on the way out.
"""

from __future__ import annotations

MAX_STEPS = 400


def exit_index(events: list[dict]) -> dict[int, int]:
    """call event index -> index of the event where that call exited."""
    return {e["call"]: e["i"] for e in events if e["kind"] != "call" and "call" in e}


def calls_of(trace: dict, fn: str, limit: int = 30) -> list[dict]:
    """Recorded calls of `fn`, with how many events each one spans."""
    events = trace["events"]
    exits = exit_index(events)
    out = []
    for e in events:
        if e["kind"] == "call" and e["fn"] == fn:
            end = exits.get(e["i"])
            x = events[end] if end is not None else None
            out.append({
                "event": e["i"],
                "args": e.get("args", {}),
                "events": (end - e["i"] + 1) if end is not None else len(events) - e["i"],
                "complete": end is not None,
                "exit": x["kind"] if x else None,
                "value": x.get("value") if x else None,
                "locals": (x.get("locals") or {}) if x else {},
                "exit_event": end,
            })
            if len(out) >= limit:
                break
    return out


def choose_call(calls: list[dict]) -> int | None:
    """Default replay: the richest complete call that fits in MAX_STEPS
    (ties go to the earliest), else the smallest one."""
    if not calls:
        return None
    fitting = [c for c in calls if c["complete"] and c["events"] <= MAX_STEPS]
    if fitting:
        return max(fitting, key=lambda c: (c["events"], -c["event"]))["event"]
    return min(calls, key=lambda c: c["events"])["event"]


def build_replay(trace: dict, call_idx: int) -> dict:
    events = trace["events"]
    if not (0 <= call_idx < len(events)) or events[call_idx]["kind"] != "call":
        raise ValueError("not a call event")
    root = events[call_idx]
    thread = root.get("thread")
    end = exit_index(events).get(call_idx)
    truncated = end is None
    stop = end if end is not None else len(events) - 1
    def thread_of(e: dict):
        # exit events in older traces carry no thread name: use their call's
        if "thread" in e or e["kind"] == "call":
            return e.get("thread")
        c = e.get("call")
        return events[c].get("thread") if isinstance(c, int) and 0 <= c < len(events) else None

    sub = [e for e in events[call_idx: stop + 1] if thread_of(e) == thread]
    if len(sub) > MAX_STEPS:
        sub = sub[:MAX_STEPS]
        truncated = True

    entry = events[root["parent"]]["fn"] if "parent" in root else None

    def root_line(stack: list[tuple]) -> int | None:
        # the line inside the replayed function that is executing right now:
        # where its direct child (if any) was called from
        return stack[1][2] if len(stack) >= 2 else None

    stack: list[tuple[int, str, int | None]] = []
    steps: list[dict] = []
    for e in sub:
        if e["kind"] == "call":
            src = stack[-1][1] if stack else entry
            stack.append((e["i"], e["fn"], e.get("call_line")))
            steps.append({
                "i": e["i"], "kind": "call", "fn": e["fn"], "from": src, "to": e["fn"],
                "args": e.get("args", {}), "depth": len(stack) - 1, "t": e["t"],
                "root_line": root_line(stack),
            })
        else:
            while stack and stack[-1][0] != e.get("call"):
                stack.pop()  # defensive: unmatched frames
            line = root_line(stack)
            if stack:
                stack.pop()
            dst = stack[-1][1] if stack else entry
            steps.append({
                "i": e["i"], "kind": e["kind"], "fn": e["fn"], "from": e["fn"], "to": dst,
                "value": e.get("value"), "depth": len(stack), "t": e["t"], "root_line": line,
            })

    order: list[str] = []
    depth: dict[str, int] = {}
    offset = 1 if entry else 0
    if entry:
        order.append(entry)
        depth[entry] = 0
    for s in steps:
        if s["kind"] == "call":
            if s["fn"] not in depth:
                order.append(s["fn"])
                depth[s["fn"]] = s["depth"] + offset
            else:
                depth[s["fn"]] = min(depth[s["fn"]], s["depth"] + offset)

    edges: dict[tuple[str, str], int] = {}
    for s in steps:
        if s["kind"] == "call" and s["from"]:
            edges[(s["from"], s["to"])] = edges.get((s["from"], s["to"]), 0) + 1

    exit_ev = events[end] if end is not None else None
    return {
        "root": {"event": call_idx, "fn": root["fn"], "args": root.get("args", {}),
                 "exit": exit_ev["kind"] if exit_ev else None,
                 "value": exit_ev.get("value") if exit_ev else None},
        "entry": entry,
        "truncated": truncated,
        "nodes": [{"id": fn, "depth": depth[fn]} for fn in order],
        "edges": [{"from": a, "to": b, "count": n} for (a, b), n in edges.items()],
        "steps": steps,
    }
