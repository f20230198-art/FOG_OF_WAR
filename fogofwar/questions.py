"""Questions with exact answers, generated from the recorded run.

Nothing here asks an LLM. Every question is about one real recorded call, and
its answer is what the trace shows that call did:

  branch  - which function a call made, when other recorded calls with other
            arguments made different ones (the arguments decide the branch)
  return  - what the call returned / yielded / raised; wrong options are other
            real values seen in the run
  count   - how many times the call invoked a callee
  calls   - fallback without a trace: which function it calls (static graph)

The predict card uses the first question; the check uses the next two.
"""

from __future__ import annotations

import hashlib
import random
import re

from . import replay as replay_mod

MAX_CALLS = 12  # recorded calls considered per function


def _name(fid: str) -> str:
    return fid.split("::")[-1].replace(".<locals>.", ".")


def _call_text(fid: str, args: dict) -> str:
    shown = ", ".join(f"{k}={v}" for k, v in args.items() if k not in ("self", "cls"))
    return f"{_name(fid)}({shown})"


def _exit_text(kind: str | None, value: str | None) -> str:
    verb = {"return": "returns", "yield": "yields", "raise": "raises"}.get(kind or "", "returns")
    return f"{verb} {value}"


def _readable(label: str, limit: int = 90) -> bool:
    """Short enough to read as an option, and not an object address."""
    return len(label) <= limit and " at 0x" not in label


def _distinct(answer: str, distractors: list[str], width: int = 48) -> list[str]:
    """Wrong options that can be told apart from the answer and each other on screen."""
    seen = {answer[:width]}
    out = []
    for d in distractors:
        if d[:width] not in seen:
            seen.add(d[:width])
            out.append(d)
    return out


def _qid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:10]


def _question(fn_id: str, kind: str, call: int | None, prompt: str, code: str | None,
              answer: str, distractors: list[str], why: dict) -> dict:
    qid = _qid(fn_id, kind, call, answer)
    opts = [answer] + [d for d in dict.fromkeys(distractors) if d != answer][:3]
    random.Random(qid).shuffle(opts)
    return {"qid": qid, "kind": kind, "call": call, "prompt": prompt, "code": code,
            "options": opts, "answer": opts.index(answer), "why": why}


def make_check(fn: dict, idx: dict, trace: dict | None, round: int = 0) -> dict:
    fid = fn["id"]
    cands: list[dict] = []
    calls = replay_mod.calls_of(trace, fid, limit=MAX_CALLS) if trace else []
    runs = []
    for c in calls:
        if not c["complete"]:
            continue
        r = replay_mod.build_replay(trace, c["event"])
        direct = [s for s in r["steps"] if s["kind"] == "call" and s["depth"] == 1]
        runs.append({"call": c, "r": r, "direct": direct, "callees": [s["fn"] for s in direct]})

    static_callees = sorted({e["to"] for e in idx["callees"].get(fid, [])})
    seen_callees = sorted({x for run in runs for x in run["callees"]})

    # ---- return: what did a call give back? (up to 3 calls with different results)
    default = replay_mod.choose_call(calls) if calls else None
    returns: list[dict] = []
    used_answers: set[str] = set()
    for run in sorted(runs, key=lambda rn: rn["call"]["event"] != default):
        c = run["call"]
        if c["exit"] is None or len(returns) >= 3:
            continue
        answer = _exit_text(c["exit"], c["value"])
        if not _readable(answer) or answer in used_answers:
            continue
        others = [_exit_text(o["call"]["exit"], o["call"]["value"]) for o in runs if o is not run]
        inner = [_exit_text(s["kind"], s.get("value")) for s in run["r"]["steps"]
                 if s["kind"] != "call" and s["depth"] == 1 and s.get("value") is not None]
        distractors = _distinct(answer, [d for d in others + inner if _readable(d)])
        if not distractors:
            continue
        exit_ev = next((s for s in reversed(run["r"]["steps"]) if s["fn"] == fid and s["kind"] != "call"), None)
        used_answers.add(answer)
        returns.append(_question(
            fid, "return", c["event"],
            f"What does {_name(fid)} give back here?", _call_text(fid, c["args"]),
            answer, distractors,
            {"text": f"In the recorded run this call {answer}.",
             "events": [c["event"]] + ([exit_ev["i"]] if exit_ev else []), "line": None},
        ))
    cands.extend(returns[:1])

    # ---- branch: a callee this call made that another call (other arguments) did not
    branch_done = False
    for run in runs:
        for x in dict.fromkeys(run["callees"]):
            missing_in = [o for o in runs if o is not run and x not in o["callees"]]
            if not missing_in:
                continue
            alternatives = [y for o in missing_in for y in o["callees"] if y not in run["callees"]]
            alternatives += [y for y in static_callees + seen_callees if y not in run["callees"]]
            if not alternatives:
                continue
            step = next(s for s in run["direct"] if s["fn"] == x)
            line = step.get("root_line")
            cands.append(_question(
                fid, "branch", run["call"]["event"],
                f"With these arguments, which of these does {_name(fid)} call?", _call_text(fid, run["call"]["args"]),
                _name(x), [_name(y) for y in alternatives],
                {"text": f"With these arguments it called {_name(x)}" + (f" from line {line}" if line else "") +
                 f". Another recorded call, {_call_text(fid, missing_in[0]['call']['args'])}, did not.",
                 "events": [run["call"]["event"], step["i"]], "line": line},
            ))
            branch_done = True
            break
        if branch_done:
            break

    # ---- count: how many times did it call X?
    for run in sorted(runs, key=lambda rn: -len(rn["callees"])):
        counts = {x: run["callees"].count(x) for x in run["callees"]}
        if not counts:
            continue
        x, n = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        options = [str(v) for v in (n + 1, n - 1, n + 2, n * 2) if v >= 0 and v != n]
        steps = [s for s in run["direct"] if s["fn"] == x]
        cands.append(_question(
            fid, "count", run["call"]["event"],
            f"In this call, how many times does {_name(fid)} call {_name(x)}?", _call_text(fid, run["call"]["args"]),
            str(n), options,
            {"text": f"The recorded call invoked {_name(x)} {n} time{'s' if n != 1 else ''}.",
             "events": [run["call"]["event"]] + [s["i"] for s in steps[:6]], "line": steps[0].get("root_line")},
        ))
        break

    cands.extend(returns[1:])

    # ---- static fallback: which of these does it call (from the code)?
    if len(cands) < 2 and static_callees:
        def surely_not_called(oid: str) -> bool:
            # a wrong option must be provably wrong: not resolved statically, not seen in the
            # trace, and its name never appears as a call in the source (obj.method() included)
            short = oid.split("::")[-1].split(".")[-1]
            return (oid not in static_callees and oid not in seen_callees and oid != fid
                    and re.search(rf"\b{re.escape(short)}\s*\(", fn["source"]) is None)

        same_file = [f["id"] for f in idx["fn"].values() if f["file"] == fn["file"] and surely_not_called(f["id"])]
        others = same_file or [f for f in idx["fn"] if surely_not_called(f)]
        if others:
            pick = static_callees[0]
            edge = next(e for e in idx["callees"][fid] if e["to"] == pick)
            cands.append(_question(
                fid, "calls", None,
                f"Reading the code, which of these does {_name(fid)} call directly?", None,
                _name(pick), [_name(o) for o in sorted(others)[:6]],
                {"text": f"It calls {_name(pick)} on line {edge['lines'][0]}.", "events": [], "line": edge["lines"][0]},
            ))

    # questions whose options are short enough to read come first (stable: order kept otherwise)
    cands.sort(key=lambda q: max(len(o) for o in q["options"]) > 48)

    if len(cands) < 2:
        reason = ("Not enough recorded behaviour to ask about this function yet. Record a run that calls it "
                  "(fog trace -- pytest) to get questions with exact answers.") if not runs else \
                 "The recorded run does not vary enough here to ask two questions with exact answers."
        return {"available": False, "reason": reason, "predict": None, "questions": [],
                "trace": trace["id"] if trace else None}

    predict = cands[0] if len(cands) >= 3 else None
    pool = cands[1:] if predict else cands
    k = (round * 2) % len(pool) if len(pool) > 2 else 0
    quiz = (pool[k:] + pool[:k])[:2]
    return {"available": True, "reason": None, "predict": predict, "questions": quiz,
            "trace": trace["id"] if trace else None, "round": round, "pool": len(pool)}


def public(q: dict | None) -> dict | None:
    """What the browser sees before answering: no answer, no evidence."""
    if q is None:
        return None
    return {k: q[k] for k in ("qid", "kind", "call", "prompt", "code", "options")}


def grade(check: dict, qid: str, choice: int) -> dict | None:
    for q in ([check["predict"]] if check["predict"] else []) + check["questions"]:
        if q["qid"] == qid:
            return {"qid": qid, "kind": q["kind"], "correct": choice == q["answer"],
                    "answer": q["options"][q["answer"]], "answer_index": q["answer"],
                    "chosen": q["options"][choice] if 0 <= choice < len(q["options"]) else None,
                    "why": q["why"], "call": q["call"], "predict": q is check["predict"]}
    return None
