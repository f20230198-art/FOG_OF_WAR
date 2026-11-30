"""Test the grounded explainer: does every claim it ships check out against the code and the run?

  python scripts/test_explainer.py [--n 12]   -> results/test_explainer.json

Takes product functions (not tests) that ran in the latest recorded trace,
spread across files, and asks the explainer about each through the configured
LLM backend. For every explanation it records how many citations the checker
verified (line numbers, quoted code, trace events, values), what was wrong in
the first draft, how many regenerations it took, and what had to be dropped
because it still could not be verified. The guarantee being tested: nothing
unverifiable reaches the reader.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fogofwar import explainer, llm, store  # noqa: E402
from fogofwar.graph import build_graph  # noqa: E402
from fogofwar.server import load_env  # noqa: E402

OUT = ROOT / "results" / "test_explainer.json"


def index(g: dict) -> dict:
    callers: dict[str, list] = {}
    callees: dict[str, list] = {}
    for e in g["edges"]:
        callers.setdefault(e["to"], []).append(e)
        callees.setdefault(e["from"], []).append(e)
    return {"fn": {f["id"]: f for f in g["functions"]}, "callers": callers, "callees": callees,
            "sha": {m["file"]: m.get("sha1") for m in g["modules"]}}


def pick(g: dict, trace: dict, n: int) -> list[dict]:
    sha = {m["file"]: m.get("sha1") for m in g["modules"]}
    ok = [f for f in g["functions"]
          if f["file"].startswith("fogofwar/") and f["id"] in trace["functions"]
          and trace["files"].get(f["file"]) == sha.get(f["file"]) and 6 <= f.get("total_lines", 0) <= 60]
    by_file: dict[str, list[dict]] = {}
    for f in sorted(ok, key=lambda f: f["id"]):
        by_file.setdefault(f["file"], []).append(f)
    out: list[dict] = []
    k = 0
    while len(out) < n and any(by_file.values()):  # round-robin across files
        for file in sorted(by_file):
            if by_file[file] and len(out) < n:
                lst = by_file[file]
                out.append(lst.pop(k % len(lst)))
        k += 1
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--parallel", type=int, default=3)
    a = ap.parse_args()
    load_env(ROOT)
    traces = sorted(store.traces_dir(ROOT).glob("*.json"), key=lambda p: p.stat().st_mtime)
    trace = store.read_json(traces[-1])
    g = build_graph(ROOT)
    idx = index(g)
    fns = pick(g, trace, a.n)
    print(f"{len(fns)} functions from {len({f['file'] for f in fns})} files; trace {trace['id']}; "
          f"backends {[b.name for b in llm.backends()]}")

    def run(f):
        t0 = time.time()
        try:
            r = explainer.explain(f, idx, trace)
        except explainer.ExplainError as e:
            return {"fn": f["id"], "error": str(e)[:300], "seconds": round(time.time() - t0, 1)}
        v = r["verification"]
        # independent re-check of what would be shown: the same checker, run again on the final answer
        after, _ = explainer.verify(r["explanation"], explainer.build_context(f, idx, trace, None))
        return {"shipped_problems": len(after), "shipped_detail": after[:5],"fn": f["id"], "lines": f["total_lines"], "backend": r.get("backend"), "model": r.get("model"),
                "checked": v.get("checked", 0), "attempts": v.get("attempts", 1),
                "first_try_problems": len(v.get("first_try_problems", [])),
                "dropped": len(v.get("dropped", [])), "dropped_detail": v.get("dropped", [])[:5],
                "seconds": round(time.time() - t0, 1), "usage": r.get("usage")}

    rows = []
    with ThreadPoolExecutor(max_workers=a.parallel) as pool:
        for row in pool.map(run, fns):
            rows.append(row)
            print(json.dumps({k: row.get(k) for k in ("fn", "checked", "attempts", "first_try_problems",
                                                      "dropped", "shipped_problems", "seconds", "error")}))
    done = [r for r in rows if "error" not in r]
    summary = {
        "explanations": len(done), "failed": len(rows) - len(done),
        "citations_checked": sum(r["checked"] for r in done),
        "first_draft_clean": sum(1 for r in done if r["first_try_problems"] == 0),
        "first_draft_problems": sum(r["first_try_problems"] for r in done),
        "regenerated": sum(1 for r in done if r["attempts"] > 1),
        "dropped_claims": sum(r["dropped"] for r in done),
        "median_seconds": sorted(r["seconds"] for r in done)[len(done) // 2] if done else None,
        "unverified_claims_shipped": sum(r["shipped_problems"] for r in done),
    }
    OUT.write_text(json.dumps({"trace": trace["id"], "summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
