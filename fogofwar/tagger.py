"""Concept tagger: which concepts does each function use? Three layers.

1. Static analysis (concepts.tag): imports, calls, syntax, strings. Certain.
2. MiniLM embeddings, run locally: the function, described in words (its name,
   docstring and identifiers), is compared with every concept's description.
   The closest concepts the AST did not find become *candidates*. Embeddings of
   identifier soup are noisy (on this repo, `tag()` scores 0.55 for
   "itertools" and uses none), so a candidate is never a tag by itself.
3. LLM fallback for the functions that have candidates: it reads the source
   and confirms which concepts the function really uses, citing one line and
   the exact code on it for each. A checker rejects every claim whose line is
   outside the function or whose code is not on that line. Verdicts are
   cached by the function's source hash, so only changed code is asked again.

Every tag records its source ("ast" or "llm") and its evidence line.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import concepts, llm, store

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
TOP_K = 5              # candidates per function
CANDIDATE_MIN = 0.25   # cosine similarity below this is not even a candidate
BATCH = 12             # functions per LLM request
PARALLEL = 3           # LLM requests in flight
PROMPT_VERSION = 1
CATALOG_VERSION = hashlib.sha1(json.dumps(concepts.catalog(), sort_keys=True).encode()).hexdigest()[:10]

_STOP = {"self", "cls", "return", "if", "else", "elif", "for", "while", "in", "def", "not", "none", "true",
         "false", "and", "or", "is", "import", "from", "as", "with", "try", "except", "finally", "raise",
         "pass", "lambda", "yield", "await", "async", "class", "del", "global", "nonlocal", "break", "continue"}


# ------------------------------------------------------------------ layer 2: embeddings

def _words(s: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return " ".join(w for w in re.split(r"[^A-Za-z0-9]+", s) if w).lower()


def chunk_text(fn: dict) -> str:
    """The function in words: name, docstring, then its identifiers in order of first use."""
    seen: list[str] = []
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", fn["source"]):
        w = _words(tok)
        if w and w not in _STOP and w not in seen:
            seen.append(w)
    name = _words(fn["qualname"].replace("<locals>", ""))
    return f"{name}. {fn.get('doc') or ''} {' '.join(seen[:80])}".strip()


def concept_text(c: concepts.Concept) -> str:
    return f"{c.label}: {c.desc}"


_model = None


def embeddings_available() -> bool:
    if os.environ.get("FOG_EMBED", "1") == "0":
        return False
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    return True


def _embed(texts: list[str]):
    """Unit vectors from MiniLM (ONNX via fastembed; the same weights as sentence-transformers)."""
    global _model
    import numpy as np
    from fastembed import TextEmbedding
    if _model is None:
        cache = Path(os.environ.get("FOG_MODEL_CACHE") or Path.home() / ".cache" / "fogofwar" / "models")
        with warnings.catch_warnings():  # huggingface_hub warns that Windows cannot symlink; it copies instead
            warnings.simplefilter("ignore")
            _model = TextEmbedding(EMBED_MODEL, cache_dir=str(cache))
    v = np.array(list(_model.embed(texts)), dtype="float32")
    return v / np.linalg.norm(v, axis=1, keepdims=True).clip(1e-9)


def candidates(funcs: list[dict]) -> dict[str, list[dict]]:
    """For each function: the closest concepts the AST did not already find."""
    if not funcs:
        return {}
    F = _embed([chunk_text(f) for f in funcs])
    C = _embed([concept_text(c) for c in concepts.CATALOG])
    S = F @ C.T
    out: dict[str, list[dict]] = {}
    for i, f in enumerate(funcs):
        have = {t["id"] for t in f.get("concepts", [])}
        ranked = sorted(range(len(concepts.CATALOG)), key=lambda j: -S[i, j])
        out[f["id"]] = [{"id": concepts.CATALOG[j].id, "score": round(float(S[i, j]), 3)}
                        for j in ranked if concepts.CATALOG[j].id not in have and S[i, j] >= CANDIDATE_MIN][:TOP_K]
    return out


# ------------------------------------------------------------------ layer 3: LLM

SCHEMA = {
    "type": "object",
    "properties": {
        "functions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "concepts": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "concept": {"type": "string"},
                                "line": {"type": "integer"},
                                "code": {"type": "string"},
                            },
                            "required": ["concept", "line", "code"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["id", "concepts"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["functions"],
    "additionalProperties": False,
}

SYSTEM = """You tag Python functions with the programming concepts a reader must understand to follow them.

You get a fixed concept catalog and some functions. For each function you see the concepts static analysis already found (certain, do not repeat them) and a few candidates suggested by an embedding model (often wrong).

Return only concepts the function itself really uses, from the catalog, by id. A concept applies when this function's own code exercises it: it calls that API, uses that syntax, or implements that technique. It does not apply because a word in a name sounds related, because a callee might use it, or because the function sits near such code. When unsure, leave it out: a wrong tag makes a developer study something the code never does.

For every concept, cite the one line that shows it best: its line number exactly as printed, and `code` copied verbatim from that line (a fragment of it is fine). Return every function you were given, with an empty list when nothing is missing."""


def _numbered(fn: dict) -> str:
    lines = fn["source"].split("\n")
    return "\n".join(f"{fn['start'] + i:>5}  {line}" for i, line in enumerate(lines))


def build_prompt(batch: list[dict], cands: dict[str, list[dict]]) -> str:
    cat = "\n".join(f"- {c.id}: {c.label}. {c.desc}" for c in concepts.CATALOG)
    parts = [f"Concept catalog:\n{cat}\n"]
    for k, f in enumerate(batch, 1):
        have = ", ".join(t["id"] for t in f.get("concepts", [])) or "none"
        maybe = ", ".join(f"{c['id']} ({c['score']:.2f})" for c in cands.get(f["id"], [])) or "none"
        parts.append(f"=== function id: f{k}\nfile: {f['file']}  ({f['qualname']})\nalready found: {have}\n"
                     f"embedding candidates: {maybe}\n{_numbered(f)}\n")
    return "\n".join(parts)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def verify(fn: dict, claims: list[dict]) -> tuple[list[dict], list[dict]]:
    """Keep claims that name a catalog concept and quote code that is on the cited line."""
    lines = fn["source"].split("\n")
    have = {t["id"] for t in fn.get("concepts", [])}
    ok: dict[str, dict] = {}
    bad: list[dict] = []
    for c in claims:
        cid, ln, code = c.get("concept"), c.get("line"), _norm(str(c.get("code", "")))
        why = None
        if cid not in concepts.BY_ID:
            why = "not in the catalog"
        elif cid in have or cid in ok:
            continue
        elif not isinstance(ln, int) or not (fn["start"] <= ln <= fn["end"]):
            why = "line outside the function"
        elif len(code) < 2 or code not in _norm(lines[ln - fn["start"]]):
            why = "code is not on that line"
        if why:
            bad.append({**c, "why": why})
        else:
            ok[cid] = {"id": cid, "line": ln, "source": "llm"}
    return list(ok.values()), bad


def cache_key(fn: dict) -> str:
    raw = json.dumps([PROMPT_VERSION, CATALOG_VERSION, fn["id"], fn["source"],
                      sorted(t["id"] for t in fn.get("concepts", []) if t.get("source") != "llm")])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def cache_path(repo: Path) -> Path:
    return store.fog_dir(repo) / "concepts_llm.json"


def _ask(batch: list[dict], cands: dict[str, list[dict]]) -> tuple[dict[str, dict], dict]:
    """One LLM request for a batch. Returns verdicts by function id, and usage."""
    prompt = build_prompt(batch, cands)
    errors = []
    for b in llm.backends():
        try:
            data, usage = b.generate(SYSTEM, prompt, SCHEMA, fast=True)
        except llm.BackendError as e:
            errors.append(f"{b.name}: {e}")
            continue
        # short ids (f1, f2, ...) in the prompt: models garble long ids when echoing them back
        by_id = {f"f{k}": f for k, f in enumerate(batch, 1)}
        out: dict[str, dict] = {}
        for item in data.get("functions", []):
            fn = by_id.get(item.get("id"))
            if fn is None:
                continue
            ok, bad = verify(fn, item.get("concepts", []))
            out[fn["id"]] = {"key": cache_key(fn), "tags": ok, "rejected": bad,
                             "backend": b.name, "model": usage.get("model"), "at": int(time.time())}
        return out, {**usage, "backend": b.name}
    raise llm.BackendError("; ".join(errors) or "No LLM available. Log in to Claude Code, or set GEMINI_API_KEY.")


def needs_llm(fn: dict, cands: dict[str, list[dict]], only_ai: bool) -> bool:
    if only_ai and fn.get("ai_fraction", 0.0) <= 0:
        return False
    return bool(cands.get(fn["id"])) or not fn.get("concepts")


def run_llm(repo: Path, graph: dict, *, only_ai: bool = True, limit: int | None = None,
            progress=print) -> dict:
    """Ask the LLM about every unsure function that has no cached verdict. Returns a summary."""
    cache: dict = store.read_json(cache_path(repo), {}) or {}
    cands = {f["id"]: f.get("concept_candidates", []) for f in graph["functions"]}
    todo = [f for f in graph["functions"]
            if needs_llm(f, cands, only_ai) and cache.get(f["id"], {}).get("key") != cache_key(f)]
    if limit is not None:
        todo = todo[:limit]
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    summary = {"functions": len(todo), "batches": len(batches), "added": 0, "rejected": 0, "failed": 0,
               "input_tokens": 0, "output_tokens": 0, "backend": None, "model": None}
    if not batches:
        return summary
    progress(f"asking the LLM about {len(todo)} functions in {len(batches)} batches")
    done = 0

    def work(batch):
        try:
            return batch, _ask(batch, cands), None
        except llm.BackendError as e:
            return batch, None, str(e)

    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        for batch, res, err in pool.map(work, batches):
            done += 1
            if err:
                summary["failed"] += len(batch)
                progress(f"  batch {done}/{len(batches)} failed: {err[:200]}")
                continue
            verdicts, usage = res
            for fid, v in verdicts.items():
                cache[fid] = v
                summary["added"] += len(v["tags"])
                summary["rejected"] += len(v["rejected"])
            summary["failed"] += len(batch) - len(verdicts)
            summary["input_tokens"] += usage.get("input_tokens", 0)
            summary["output_tokens"] += usage.get("output_tokens", 0)
            summary["backend"], summary["model"] = usage.get("backend"), usage.get("model")
            store.write_json(cache_path(repo), cache)  # keep progress if interrupted
            progress(f"  batch {done}/{len(batches)}: +{sum(len(v['tags']) for v in verdicts.values())} tags")
    return summary


# ------------------------------------------------------------------ merge into the map

def annotate(repo: Path, graph: dict, *, embed: bool = True) -> None:
    """Add MiniLM candidates and cached LLM tags to every function in the graph."""
    funcs = graph["functions"]
    for f in funcs:
        f["concepts"] = [t for t in f.get("concepts", []) if t.get("source") != "llm"]
    if embed and embeddings_available():
        cands = candidates(funcs)
        for f in funcs:
            f["concept_candidates"] = cands.get(f["id"], [])
        graph["tagger"] = {"embeddings": EMBED_MODEL}
    else:
        graph["tagger"] = {"embeddings": None}
    merge_llm(repo, graph)


def merge_llm(repo: Path, graph: dict) -> None:
    """Attach cached LLM verdicts whose function source still matches."""
    funcs = graph["functions"]
    for f in funcs:
        f["concepts"] = [t for t in f.get("concepts", []) if t.get("source") != "llm"]
    graph.setdefault("tagger", {"embeddings": None})
    cache: dict = store.read_json(cache_path(repo), {}) or {}
    confirmed = pending = 0
    for f in funcs:
        v = cache.get(f["id"])
        if v and v.get("key") == cache_key(f):
            f["concepts"] = f["concepts"] + v["tags"]
            f["concepts_checked"] = True
            confirmed += 1
        else:
            f["concepts_checked"] = False
            pending += needs_llm(f, {f["id"]: f.get("concept_candidates", [])}, only_ai=True)
    graph["tagger"].update({"llm_checked": confirmed, "llm_pending": pending})
