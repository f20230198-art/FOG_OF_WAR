"""Grounded explainer: Claude explains one function from its code, call graph
and a real recorded run, and every citation is checked before it is shown.

Output is structured JSON (summary, steps, example). Each step cites:
  * line numbers inside the function, plus the exact code fragment on them,
  * trace event ids from the recorded call, plus values quoted from them.
`verify()` checks all of that against the repo and the trace. Failures go back
to Claude for a corrected answer (up to MAX_ATTEMPTS); anything still wrong is
dropped, and the report says so.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import replay as replay_mod
from . import store

MODEL = os.environ.get("FOG_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("FOG_EFFORT", "high")
MAX_ATTEMPTS = 3
PROMPT_VERSION = 1

_CITE = {
    "lines": {"type": "array", "items": {"type": "integer"},
              "description": "Line numbers (as numbered in the source) this is about."},
    "code": {"type": "string",
             "description": "The exact code fragment from those lines, copied verbatim. Empty string if none."},
    "events": {"type": "array", "items": {"type": "integer"},
               "description": "Event ids from the recorded run that show this happening."},
    "values": {
        "type": "array",
        "description": "Values quoted exactly as they appear in the cited events.",
        "items": {
            "type": "object",
            "properties": {"event": {"type": "integer"}, "value": {"type": "string"}},
            "required": ["event", "value"],
            "additionalProperties": False,
        },
    },
}

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "One sentence a busy developer can read in five seconds."},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "text": {"type": "string"}, **_CITE},
                "required": ["title", "text", "lines", "code", "events", "values"],
                "additionalProperties": False,
            },
        },
        "example": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "events": _CITE["events"],
                "values": _CITE["values"],
            },
            "required": ["text", "events", "values"],
            "additionalProperties": False,
        },
    },
    "required": ["summary", "steps", "example"],
    "additionalProperties": False,
}

SYSTEM = """You explain one Python function to a developer who did not write it; an AI coding agent did.

You get the function's source with its real line numbers, the functions it calls and that call it, and usually a recorded run: the actual calls, arguments and return values captured while the project's tests ran. Your explanation must be grounded in that material, because every citation is checked by a program before anyone sees it.

What to write:
- summary: one plain sentence saying what the function is for and what it gives back.
- steps: 3 to 6 steps in the order the code runs. Each has a short title and 1 to 3 plain sentences. Cite the line numbers the step is about and copy the exact code fragment from those lines into `code`. When the recorded run shows the step happening, cite those event ids and quote the real values in `values`, exactly as they appear in the run.
- example: walk through the recorded call with its real values, citing the events. If there is no recorded run, say in one sentence that the function was not exercised, and leave events and values empty.

Rules:
- Only cite line numbers that appear in the numbered source. Only cite event ids that appear in the recorded run.
- Quote values character for character from the run. Values longer than 80 characters were cut with a trailing ellipsis; quote the visible part.
- Prefer the concrete over the general: "here `user_id` was `42`, so it calls `revoke_all`" beats "it handles the user".
- If the run never reached a branch, say that instead of guessing what would happen there.
- Write plainly. No hype, no filler, no headings or bullet lists inside text. Put code and values in backticks.
- If a <reader> block is present, write for that person: skip the basics of what they already know, spend your words on what they are still learning, and follow their preferred style and depth. Personalising never relaxes the citation rules."""


class ExplainError(Exception):
    pass


# ---------------------------------------------------------------- context

def _norm(s: str) -> str:
    return " ".join(s.split())


def resolve_call(fn: dict, trace: dict | None, call: int | None) -> tuple[str | None, int | None]:
    """Which recorded call an explanation is grounded in (same default as the replay)."""
    if not trace:
        return None, None
    calls = replay_mod.calls_of(trace, fn["id"])
    if not calls:
        return None, None
    return trace["id"], (call if call is not None else replay_mod.choose_call(calls))


STYLE_HINT = {
    "analogy-first": "open each tricky step with a short everyday analogy, then tie it to the exact code",
    "visual-first": "describe each step as a movement through the functions, the way the replay animates it",
    "code-first": "lead with the code itself; keep prose minimal",
}


def reader_block(reader: dict) -> str:
    """Who is reading, from the learner model (PRD section 8)."""
    lines = [f"experience: {reader.get('experience', 'unknown')}"]
    if reader.get("style"):
        lines.append(f"prefers: {reader['style']} ({STYLE_HINT.get(reader['style'], '')})")
    if reader.get("depth") == "gist":
        lines.append("wants: the gist, at most 3 steps")
    if reader.get("known"):
        lines.append("already knows, so do not explain the basics of: " + ", ".join(reader["known"]))
    if reader.get("learning"):
        lines.append("is still learning, so explain carefully: " + ", ".join(reader["learning"]))
    return "<reader>\n" + "\n".join(lines) + "\n</reader>\n\n"


def build_context(fn: dict, graph_index: dict, trace: dict | None, call: int | None,
                  reader: dict | None = None) -> dict:
    """Everything the explainer may cite, plus the prompt text that shows it."""
    lines = {fn["start"] + k: text for k, text in enumerate(fn["source"].split("\n"))}
    width = len(str(fn["end"]))
    src = "\n".join(f"{n:>{width}} | {t}" for n, t in lines.items())

    def describe(nid: str) -> str:
        o = graph_index["fn"].get(nid)
        if not o:
            return f"- {nid.split('::')[-1]}"
        sig = o["source"].split("\n")[o["lineno"] - o["start"]].strip()
        doc = f" -- {o['doc']}" if o.get("doc") else ""
        return f"- {o['qualname']} ({o['file']}:{o['lineno']}): {sig}{doc}"

    callees = sorted({e["to"] for e in graph_index["callees"].get(fn["id"], [])})
    callers = sorted({e["from"] for e in graph_index["callers"].get(fn["id"], [])})

    events: dict[int, dict] = {}
    run_text = "none: this function was not called in the recorded run"
    call_event = None
    trace_id = None
    if trace:
        calls = replay_mod.calls_of(trace, fn["id"])
        if calls:
            call_event = call if call is not None else replay_mod.choose_call(calls)
            r = replay_mod.build_replay(trace, call_event)
            trace_id = trace["id"]
            # traced callers/callees count too
            for s in r["steps"]:
                if s["kind"] == "call" and s["from"] == fn["id"]:
                    callees = sorted(set(callees) | {s["fn"]})
            if r["entry"]:
                callers = sorted(set(callers) | {r["entry"]})
            rows = []
            for s in r["steps"]:
                ev = trace["events"][s["i"]]
                events[s["i"]] = ev
                name = s["fn"].split("::")[-1].replace(".<locals>.", ".")
                pad = "  " * s["depth"]
                if s["kind"] == "call":
                    args = ", ".join(f"{k}={v}" for k, v in s.get("args", {}).items())
                    rows.append(f"[event {s['i']}] {pad}call {name}({args})")
                else:
                    rows.append(f"[event {s['i']}] {pad}{s['kind']} from {name}: {s.get('value')}")
            more = " (cut short: the call ran longer than the replay window)" if r["truncated"] else ""
            run_text = (f"command: {' '.join(trace['command'])}\n"
                        f"replaying call event {call_event}, one of {len(calls)} recorded calls{more}\n" + "\n".join(rows))

    prompt = (
        f"<function id=\"{fn['id']}\" file=\"{fn['file']}\" lines=\"{fn['start']}-{fn['end']}\">\n{src}\n</function>\n\n"
        f"<calls>\n{chr(10).join(describe(c) for c in callees) or 'nothing else in this repo'}\n</calls>\n\n"
        f"<called_by>\n{chr(10).join(describe(c) for c in callers) or 'nothing in this repo'}\n</called_by>\n\n"
        f"<recorded_run>\n{run_text}\n</recorded_run>\n\n"
        + (reader_block(reader) if reader else "")
        + "Explain this function. Return JSON matching the schema."
    )
    return {"lines": lines, "events": events, "prompt": prompt, "call_event": call_event,
            "trace_id": trace_id, "has_run": bool(events)}


# ---------------------------------------------------------------- verification

LINE_REF = re.compile(r"\blines?\s+(\d+)(?:\s*(?:-|–|to)\s*(\d+))?", re.I)
EVENT_REF = re.compile(r"\bevents?\s+(\d+)", re.I)


def _event_strings(ev: dict) -> list[str]:
    out = [str(v) for v in ev.get("args", {}).values()]
    out += [f"{k}={v}" for k, v in ev.get("args", {}).items()]
    if ev.get("value") is not None:
        out.append(str(ev["value"]))
    return [_norm(s) for s in out]


def _check_value(ctx: dict, ev_id: int, value: str) -> str | None:
    ev = ctx["events"].get(ev_id)
    if ev is None:
        return f"event {ev_id} is not part of the recorded call"
    v = value.strip()
    if len(v) > 1:
        v = v.removesuffix("…").removesuffix("...")
    v = _norm(v)
    if not v or not any(v in s for s in _event_strings(ev)):
        return f"value `{value}` does not appear in event {ev_id}"
    return None


def _text_refs(ctx: dict, text: str, where: str, lo: int, hi: int) -> list[str]:
    problems = []
    for m in LINE_REF.finditer(text):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        for n in (a, b):
            if not lo <= n <= hi:
                problems.append(f"{where}: text mentions line {n}, but the function spans lines {lo}-{hi}")
    for m in EVENT_REF.finditer(text):
        e = int(m.group(1))
        if e not in ctx["events"]:
            problems.append(f"{where}: text mentions event {e}, which is not in the recorded call")
    return problems


def verify(expl: dict, ctx: dict) -> tuple[list[str], dict]:
    """Returns (problems, per-item report). Each problem names the item it belongs to."""
    lo, hi = min(ctx["lines"]), max(ctx["lines"])
    problems: list[str] = []
    bad_steps: dict[int, list[str]] = {}
    checked = 0

    problems += _text_refs(ctx, expl["summary"], "summary", lo, hi)

    for k, st in enumerate(expl["steps"], 1):
        where = f"step {k} ({st['title']})"
        p: list[str] = []
        if not st["lines"]:
            p.append(f"{where}: cites no lines")
        for n in st["lines"]:
            checked += 1
            if not lo <= n <= hi:
                p.append(f"{where}: line {n} is outside the function (lines {lo}-{hi})")
        if st["code"].strip():
            checked += 1
            cited = _norm(" ".join(ctx["lines"].get(n, "") for n in sorted(set(st["lines"]))))
            if _norm(st["code"]) not in cited:
                p.append(f"{where}: code `{st['code'][:60]}` is not on the cited lines {st['lines']}")
        for e in st["events"]:
            checked += 1
            if e not in ctx["events"]:
                p.append(f"{where}: event {e} is not part of the recorded call")
        for v in st["values"]:
            checked += 1
            err = _check_value(ctx, v["event"], v["value"])
            if err:
                p.append(f"{where}: {err}")
        p += _text_refs(ctx, st["text"], where, lo, hi)
        if p:
            bad_steps[k] = p
            problems += p

    ex = expl["example"]
    for e in ex["events"]:
        checked += 1
        if e not in ctx["events"]:
            problems.append(f"example: event {e} is not part of the recorded call")
    for v in ex["values"]:
        checked += 1
        err = _check_value(ctx, v["event"], v["value"])
        if err:
            problems.append(f"example: {err}")
    if ctx["has_run"] and not ex["events"]:
        problems.append("example: cites no events, but a recorded run was provided")
    problems += _text_refs(ctx, ex["text"], "example", lo, hi)
    return problems, {"checked": checked, "bad_steps": bad_steps}


def prune(expl: dict, ctx: dict, report: dict) -> tuple[dict, list[str]]:
    """Last resort after MAX_ATTEMPTS: drop whatever still fails."""
    dropped: list[str] = []
    steps = []
    for k, st in enumerate(expl["steps"], 1):
        if k in report["bad_steps"]:
            dropped.append(f"step {k} ({st['title']}): " + "; ".join(report["bad_steps"][k]))
        else:
            steps.append(st)
    ex = dict(expl["example"])
    good_events = [e for e in ex["events"] if e in ctx["events"]]
    good_values = [v for v in ex["values"] if _check_value(ctx, v["event"], v["value"]) is None]
    if len(good_events) != len(ex["events"]) or len(good_values) != len(ex["values"]):
        dropped.append("example: removed citations that did not match the run")
    ex["events"], ex["values"] = good_events, good_values
    summary = expl["summary"]
    if _text_refs(ctx, summary, "summary", min(ctx["lines"]), max(ctx["lines"])):
        dropped.append("summary: mentioned lines or events that do not exist")
        summary = ""
    return {"summary": summary, "steps": steps, "example": ex}, dropped


# ---------------------------------------------------------------- generation

def _client():
    try:
        import anthropic
    except ImportError as e:  # pragma: no cover
        raise ExplainError("The `anthropic` package is not installed: pip install -e .") from e
    return anthropic, anthropic.Anthropic()


def _call(anthropic, client, messages: list) -> tuple[dict, list, dict]:
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
    if resp.stop_reason == "refusal":
        raise ExplainError("Claude declined to explain this code.")
    if resp.stop_reason == "max_tokens":
        raise ExplainError("The explanation ran past the token limit.")
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if text is None:
        raise ExplainError("Claude returned no explanation text.")
    return json.loads(text), resp.content, {**usage, "model": resp.model}


def explain(fn: dict, graph_index: dict, trace: dict | None, call: int | None = None,
            reader: dict | None = None) -> dict:
    ctx = build_context(fn, graph_index, trace, call, reader)
    anthropic, client = _client()
    messages: list = [{"role": "user", "content": ctx["prompt"]}]
    attempts: list[dict] = []
    t0 = time.time()
    expl = report = None
    problems: list[str] = []
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            expl, content, usage = _call(anthropic, client, messages)
            problems, report = verify(expl, ctx)
            attempts.append({"attempt": attempt, "problems": problems, **usage})
            if not problems:
                break
            # regenerate: show Claude exactly which citations failed
            messages = messages + [
                {"role": "assistant", "content": content},
                {"role": "user", "content": "A program checked your citations against the source and the recorded run. "
                 "These failed:\n- " + "\n- ".join(problems) +
                 "\nReturn the full JSON again with every citation corrected. Drop a claim rather than cite something that is not there."},
            ]
    except anthropic.AuthenticationError as e:
        raise ExplainError("The Anthropic API key was rejected. Check ANTHROPIC_API_KEY in your .env.") from e
    except anthropic.PermissionDeniedError as e:
        raise ExplainError("This API key cannot use the model " + MODEL + ".") from e
    except anthropic.RateLimitError as e:
        raise ExplainError("Rate limited by the Anthropic API. Try again in a minute.") from e
    except anthropic.APIConnectionError as e:
        raise ExplainError("Could not reach the Anthropic API.") from e
    except anthropic.APIStatusError as e:
        raise ExplainError(f"Anthropic API error {e.status_code}: {e.message}") from e
    except TypeError as e:
        if "api_key" in str(e) or "auth" in str(e).lower():
            raise ExplainError("No Anthropic API key found. Add ANTHROPIC_API_KEY to a .env file.") from e
        raise

    dropped: list[str] = []
    if problems:
        expl, dropped = prune(expl, ctx, report)
        _, report = verify(expl, ctx)
    return {
        "version": PROMPT_VERSION,
        "fn": fn["id"],
        "source_hash": hashlib.sha1(fn["source"].encode()).hexdigest()[:16],
        "trace": ctx["trace_id"],
        "call_event": ctx["call_event"],
        "model": attempts[-1]["model"] if attempts else MODEL,
        "effort": EFFORT,
        "created_at": int(time.time()),
        "seconds": round(time.time() - t0, 1),
        "explanation": expl,
        "verification": {
            "checked": report["checked"],
            "attempts": len(attempts),
            "first_try_problems": attempts[0]["problems"] if attempts else [],
            "dropped": dropped,
        },
        "usage": {
            "input_tokens": sum(a["input_tokens"] for a in attempts),
            "output_tokens": sum(a["output_tokens"] for a in attempts),
        },
    }


# ---------------------------------------------------------------- cache

def cache_key(fn: dict, trace_id: str | None, call_event: int | None, reader: dict | None = None) -> str:
    raw = json.dumps([PROMPT_VERSION, MODEL, EFFORT, fn["id"], fn["source"], trace_id, call_event, reader],
                     sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def cache_path(repo: Path, key: str) -> Path:
    return store.fog_dir(repo) / "explanations" / f"{key}.json"
