"""Test the concept tagger on AI-written code from the AIDev dataset (PRD section 11).

  python scripts/test_tagger_aidev.py sample     # pick 100 AI-written Python functions
  python scripts/test_tagger_aidev.py label      # hand-label them (blind: predictions are hidden)
  python scripts/test_tagger_aidev.py predict    # run the tagger: AST, AST+MiniLM, AST+MiniLM+LLM
  python scripts/test_tagger_aidev.py score      # precision / recall per concept -> results/test_tagger.json

Where the code comes from: AIDev (hao-li/AIDev on Hugging Face) records pull
requests opened by coding agents (Codex, Devin, Copilot, Cursor, Claude Code)
with every commit's per-file patch. For a file the agent *added*, the patch is
the whole file, so the file can be rebuilt exactly with no GitHub calls. We
read one row group of the 12 GB parquet file with HTTP range requests, keep
added .py files whose patch is complete, and take one function per pull request.

The rebuilt code stays in .cache/ (git-ignored; it belongs to its authors).
Only ids, hand labels and scores are committed under results/.
"""

from __future__ import annotations

import argparse
import ast
import json
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fogofwar import concepts, llm, tagger  # noqa: E402
from fogofwar.scanner import scan  # noqa: E402

CACHE = ROOT / ".cache" / "aidev"
SAMPLE = CACHE / "sample.jsonl"          # code (not committed)
PRED = CACHE / "predictions.json"
LABELS = ROOT / "results" / "tagger_aidev_labels.jsonl"   # hand labels (committed)
# Labels written by Claude (Opus 5.5) reading each function blind to the tagger's output.
# Kept apart from hand labels and always reported as Claude labels.
CLAUDE_LABELS = ROOT / "results" / "tagger_aidev_labels_claude.jsonl"
IDS = ROOT / "results" / "tagger_aidev_sample.json"        # which functions (committed)
OUT = ROOT / "results" / "test_tagger.json"
REPO = "datasets/hao-li/AIDev"


def jl_read(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


# ------------------------------------------------------------------ sample

def rebuild(patch: str, additions: int) -> str | None:
    """The file an 'added' patch creates, or None if the patch is partial."""
    if not patch or not patch.startswith("@@ -0,0 +1"):
        return None
    lines = [ln[1:] for ln in patch.split("\n") if ln.startswith("+")]
    return "\n".join(lines) if len(lines) == additions else None


def cmd_sample(a) -> None:
    import pyarrow.parquet as pq
    from huggingface_hub import HfFileSystem

    fs = HfFileSystem()
    rng = random.Random(a.seed)
    details = pq.ParquetFile(fs.open(f"{REPO}/pr_commit_details.parquet", "rb"))
    # The file is ordered by agent, so one row group per agent gives a stratified sample.
    groups = [int(g) for g in a.groups.split(",")]

    prs = pq.read_table(fs.open(f"{REPO}/pull_request.parquet", "rb"), columns=["id", "agent", "repo_url"]).to_pylist()
    pr_info = {r["id"]: r for r in prs}
    print(f"{len(pr_info)} agent pull requests in the curated table")

    picked: list[dict] = []
    seen_pr: set = set()
    per_agent: dict[str, int] = {}
    for gi in groups:
        if len(picked) >= a.n:
            break
        t0 = time.time()
        meta = details.read_row_group(gi, columns=["filename", "status", "additions", "pr_id"]).to_pylist()
        rows = [i for i, r in enumerate(meta) if (r["filename"] or "").endswith(".py") and r["status"] == "added"
                and 15 <= (r["additions"] or 0) <= 600 and r["pr_id"] in pr_info
                and "test" not in r["filename"].lower().rsplit("/", 1)[-1]]
        if not rows:
            continue
        full = details.read_row_group(gi, columns=["sha", "filename", "additions", "pr_id", "patch"]).to_pylist()
        print(f"row group {gi}: {len(rows)} added .py files ({time.time() - t0:.0f}s)")
        rng.shuffle(rows)
        for i in rows:
            r = full[i]
            info = pr_info[r["pr_id"]]
            if r["pr_id"] in seen_pr or per_agent.get(info["agent"], 0) >= a.quota:
                continue
            src = rebuild(r["patch"], int(r["additions"]))
            if src is None:
                continue
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   and 4 <= (n.end_lineno or n.lineno) - n.lineno + 1 <= 60]
            if not fns:
                continue
            n = rng.choice(fns)
            per_agent[info["agent"]] = per_agent.get(info["agent"], 0) + 1
            picked.append({"uid": f"{r['pr_id']}:{r['filename']}:{n.lineno}", "agent": info["agent"],
                           "repo": info["repo_url"], "pr_id": r["pr_id"], "sha": r["sha"],
                           "filename": r["filename"], "line": n.lineno, "file_source": src})
            seen_pr.add(r["pr_id"])
            if len(picked) >= a.n:
                break
    CACHE.mkdir(parents=True, exist_ok=True)
    SAMPLE.write_text("\n".join(json.dumps(p) for p in picked) + "\n", encoding="utf-8")
    IDS.parent.mkdir(exist_ok=True)
    IDS.write_text(json.dumps({"seed": a.seed, "row_groups": groups, "quota_per_agent": a.quota, "source": "hao-li/AIDev pr_commit_details (status=added, .py)",
                               "items": [{k: p[k] for k in ("uid", "agent", "repo", "pr_id", "sha", "filename", "line")}
                                         for p in picked]}, indent=1), encoding="utf-8")
    agents: dict[str, int] = {}
    for p in picked:
        agents[p["agent"]] = agents.get(p["agent"], 0) + 1
    print(f"sampled {len(picked)} functions from {len(seen_pr)} pull requests: {agents}")


# ------------------------------------------------------------------ tagging one function

def scan_item(item: dict) -> dict | None:
    """The scanner's view of the sampled function (AST tags, source, lines)."""
    with tempfile.TemporaryDirectory(prefix="fog-aidev-") as d:
        name = Path(item["filename"]).name
        (Path(d) / name).write_text(item["file_source"], encoding="utf-8")
        g = scan(Path(d))
    for f in g["functions"]:
        if f["lineno"] == item["line"] or f["start"] == item["line"]:
            return {**f, "id": item["uid"], "ai_fraction": 1.0}
    return None


# ------------------------------------------------------------------ label

def cmd_label(a) -> None:
    items = jl_read(SAMPLE)
    if not items:
        sys.exit("run `sample` first")
    done = {x["uid"] for x in jl_read(LABELS)}
    ids = [c.id for c in concepts.CATALOG]
    by_area: dict[str, list[str]] = {}
    for c in concepts.CATALOG:
        by_area.setdefault(c.area, []).append(c.id)
    cheat = "\n".join(f"  {area:13} {' '.join(v)}" for area, v in by_area.items())
    todo = [x for x in items if x["uid"] not in done]
    print(f"{len(done)} labelled, {len(todo)} to go. Type the concept ids this function itself uses, "
          f"separated by spaces. Empty = none. '?' = descriptions. 'q' = stop (progress is saved).\n")
    for k, item in enumerate(todo, 1):
        f = scan_item(item)
        if f is None:
            continue
        print("=" * 100)
        print(f"[{len(done) + k}/{len(items)}] {item['repo']}  {item['filename']}  ({item['agent']})")
        for i, line in enumerate(f["source"].split("\n")):
            print(f"{f['start'] + i:>5}  {line}")
        print("-" * 100)
        print(cheat)
        while True:
            ans = input("concepts> ").strip()
            if ans == "q":
                return
            if ans == "?":
                for c in concepts.CATALOG:
                    print(f"  {c.id:18} {c.label}: {c.desc}")
                continue
            got = ans.replace(",", " ").split()
            bad = [x for x in got if x not in ids]
            if bad:
                hint = {b: [i for i in ids if b in i or i.startswith(b[:3])][:5] for b in bad}
                print(f"  unknown: {hint}")
                continue
            break
        with LABELS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"uid": item["uid"], "concepts": sorted(set(got)), "at": int(time.time())}) + "\n")


# ------------------------------------------------------------------ predict

def cmd_predict(a) -> None:
    items = jl_read(SAMPLE)
    fns = [f for f in (scan_item(x) for x in items) if f]
    print(f"{len(fns)} functions scanned")
    cands = tagger.candidates(fns)
    pred = {"embed_model": tagger.EMBED_MODEL, "candidate_min": tagger.CANDIDATE_MIN, "top_k": tagger.TOP_K,
            "functions": {}}
    for f in fns:
        pred["functions"][f["id"]] = {"ast": sorted({t["id"] for t in f["concepts"]}),
                                      "candidates": cands.get(f["id"], []), "llm": None}
    old = json.loads(PRED.read_text(encoding="utf-8")) if PRED.exists() else {"functions": {}}
    for uid, v in old.get("functions", {}).items():   # keep LLM verdicts already paid for
        if uid in pred["functions"] and v.get("llm") is not None and v.get("llm_key") == tagger.cache_key(
                next(f for f in fns if f["id"] == uid)):
            pred["functions"][uid].update(llm=v["llm"], llm_rejected=v.get("llm_rejected", []), llm_key=v["llm_key"])
    if not a.no_llm:
        todo = [f for f in fns if pred["functions"][f["id"]]["llm"] is None and tagger.needs_llm(f, cands, False)]
        batches = [todo[i:i + tagger.BATCH] for i in range(0, len(todo), tagger.BATCH)]
        print(f"LLM: {len(todo)} functions in {len(batches)} batches via {[b.name for b in llm.backends()]}")
        for i, b in enumerate(batches, 1):
            try:
                verdicts, usage = tagger._ask(b, cands)
            except llm.BackendError as e:
                print(f"  batch {i} failed: {e}")
                continue
            for uid, v in verdicts.items():
                pred["functions"][uid].update(llm=[t["id"] for t in v["tags"]], llm_rejected=v["rejected"],
                                              llm_key=v["key"], llm_model=v["model"])
            print(f"  batch {i}/{len(batches)} ({usage.get('model')})")
            PRED.write_text(json.dumps(pred, indent=1), encoding="utf-8")
        for f in fns:  # functions with nothing unsure: the LLM adds nothing
            if pred["functions"][f["id"]]["llm"] is None and not tagger.needs_llm(f, cands, False):
                pred["functions"][f["id"]]["llm"] = []
    PRED.write_text(json.dumps(pred, indent=1), encoding="utf-8")
    print(f"wrote {PRED}")


# ------------------------------------------------------------------ score

def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f1 = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"precision": None if p is None else round(p, 3), "recall": None if r is None else round(r, 3),
            "f1": None if f1 is None else round(f1, 3), "tp": tp, "fp": fp, "fn": fn}


def cmd_score(a) -> None:
    src = CLAUDE_LABELS if a.claude else LABELS
    labels = {x["uid"]: set(x["concepts"]) for x in jl_read(src)}
    pred = json.loads(PRED.read_text(encoding="utf-8"))["functions"]
    uids = [u for u in labels if u in pred and pred[u].get("llm") is not None]
    if not uids:
        sys.exit("no labelled functions with predictions yet")
    variants = {
        "ast": lambda p: set(p["ast"]),
        # naive embedding baseline: accept the top MiniLM candidate when it clears the bar
        f"ast+minilm(top1>={a.tau})": lambda p: set(p["ast"]) | {c["id"] for c in p["candidates"][:1] if c["score"] >= a.tau},
        "ast+minilm+llm": lambda p: set(p["ast"]) | set(p["llm"]),
    }
    pm = json.loads(PRED.read_text(encoding="utf-8"))
    llm_models = sorted({v.get("llm_model") for v in pred.values() if v.get("llm_model")})
    out = {"n_functions": len(uids), "n_labels": sum(len(labels[u]) for u in uids),
           "labelled_by": ("Claude Opus 5.5, reading each function blind to the tagger output (not hand labels)"
                           if a.claude else "hand labels"),
           "labels_file": src.relative_to(ROOT).as_posix(),
           "tagger": {"embeddings": pm.get("embed_model"), "candidate_min": pm.get("candidate_min"),
                      "top_k": pm.get("top_k"), "llm": llm_models},
           "variants": {}}
    for name, fn in variants.items():
        per: dict[str, list[int]] = {}
        TP = FP = FN = 0
        for u in uids:
            gold, got = labels[u], fn(pred[u])
            for c in gold | got:
                s = per.setdefault(c, [0, 0, 0])
                if c in gold and c in got:
                    s[0] += 1
                elif c in got:
                    s[1] += 1
                else:
                    s[2] += 1
            TP += len(gold & got)
            FP += len(got - gold)
            FN += len(gold - got)
        out["variants"][name] = {"micro": prf(TP, FP, FN),
                                 "per_concept": {c: {**prf(*v), "support": v[0] + v[2]}
                                                 for c, v in sorted(per.items(), key=lambda kv: -(kv[1][0] + kv[1][2]))}}
    out_path = OUT.with_name("test_tagger_claude_labels.json") if a.claude else OUT
    out_path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    for name, v in out["variants"].items():
        m = v["micro"]
        print(f"{name:28} precision {m['precision']}  recall {m['recall']}  F1 {m['f1']}")
    print(f"{len(uids)} functions, {out['n_labels']} labels ({out['labelled_by']}); wrote {out_path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("sample")
    p.add_argument("--n", type=int, default=100)
    p.add_argument("--seed", type=int, default=7)
    # Codex, Cursor, Devin, Claude Code, Jules (+Claude Code), Copilot
    p.add_argument("--groups", default="3,8,10,12,43,47")
    p.add_argument("--quota", type=int, default=17)
    sub.add_parser("label")
    p = sub.add_parser("predict")
    p.add_argument("--no-llm", action="store_true")
    p = sub.add_parser("score")
    p.add_argument("--tau", type=float, default=0.35)
    p.add_argument("--claude", action="store_true", help="score against the Claude labels, not hand labels")
    a = ap.parse_args()
    {"sample": cmd_sample, "label": cmd_label, "predict": cmd_predict, "score": cmd_score}[a.cmd](a)


if __name__ == "__main__":
    main()
