"""Local API on port 4242: serves the map, tiles, traces and the built web app."""

from __future__ import annotations

import os
import re
import threading
import time
import webbrowser
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent_profile, concepts, explainer, learner, llm, questions, replay, routes, store, whatif
from .graph import FOG_THRESHOLD, debt_stats, is_fogged, is_understood, source_hash

WEB_DIR = Path(os.environ.get("FOG_WEB_DIR", Path(__file__).resolve().parent.parent / "web" / "out"))
TRACE_NAME_RE = re.compile(r"^[\w.-]+$")


class _Cache:
    """Reload JSON files only when they change on disk."""

    def __init__(self):
        self._data: dict[Path, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, path: Path):
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            return None
        with self._lock:
            hit = self._data.get(path)
            if hit and hit[0] == mtime:
                return hit[1]
        data = store.read_json(path)
        with self._lock:
            self._data[path] = (mtime, data)
        return data


class WhatIfRequest(BaseModel):
    id: str
    call: int
    args: dict[str, str]


class TileRef(BaseModel):
    id: str


class AnswerRequest(BaseModel):
    id: str
    qid: str
    choice: int
    round: int = 0


class ClearRequest(BaseModel):
    id: str
    answers: dict[str, int]
    round: int = 0


class ProfileRequest(BaseModel):
    experience: str
    strong: list[str] = []
    weak: list[str] = []
    new: list[str] = []
    style: str = "code-first"
    depth: str = "full"


class CalibrationAnswer(BaseModel):
    id: str
    qid: str
    choice: int


class CalibrationRequest(BaseModel):
    answers: list[CalibrationAnswer]


class ExplainRequest(BaseModel):
    id: str
    call: int | None = None
    refresh: bool = False


def load_env(repo: Path) -> None:
    """API keys come only from the environment or a git-ignored .env file."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    for d in (Path.cwd(), Path(__file__).resolve().parent.parent, repo):
        if (d / ".env").is_file():
            load_dotenv(d / ".env", override=False)


def create_app(repo: Path) -> FastAPI:
    repo = repo.resolve()
    load_env(repo)
    cache = _Cache()
    lock = threading.Lock()
    app = FastAPI(title="Fog of War", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )

    def graph() -> dict:
        g = cache.get(store.graph_path(repo))
        if g is None:
            raise HTTPException(404, f"No map yet. Run `fog init` in {repo.name}.")
        return g

    def index(g: dict) -> dict:
        idx = g.get("_index")
        if idx is None:
            callers: dict[str, list[dict]] = {}
            callees: dict[str, list[dict]] = {}
            for e in g["edges"]:
                callers.setdefault(e["to"], []).append(e)
                callees.setdefault(e["from"], []).append(e)
            idx = g["_index"] = {"fn": {f["id"]: f for f in g["functions"]}, "callers": callers, "callees": callees,
                                 "sha": {m["file"]: m.get("sha1") for m in g["modules"]}}
        return idx

    def trace_files() -> list[Path]:
        d = store.traces_dir(repo)
        return sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if d.exists() else []

    def latest_trace() -> dict | None:
        files = trace_files()
        return cache.get(files[0]) if files else None

    def understood() -> dict:
        return store.load_state(repo)["understood"]

    def fresh(tr: dict | None, file: str) -> bool:
        # the recorded run describes this file only if the file has not changed since
        if not tr or "files" not in tr:
            return False
        recorded = tr["files"].get(file)
        return recorded is not None and recorded == index(graph())["sha"].get(file)

    def trace_for(f: dict) -> dict | None:
        tr = latest_trace()
        return tr if fresh(tr, f["file"]) else None

    def trace_stale(f: dict) -> bool:
        tr = latest_trace()
        return bool(tr) and f["id"] in tr.get("functions", {}) and not fresh(tr, f["file"])

    # ------------------------------------------------------------ routes
    @app.get("/api/health")
    def health():
        return {"ok": True, "repo": repo.name}

    @app.get("/api/pulse")
    def get_pulse():
        """Cheap change marker the map polls: a rebuild (e.g. after Claude edits a file) or a clear changes it."""
        def mt(p: Path) -> int:
            try:
                return p.stat().st_mtime_ns
            except FileNotFoundError:
                return 0
        return {"graph": mt(store.graph_path(repo)), "state": mt(store.state_path(repo))}

    @app.get("/api/map")
    def get_map():
        g = graph()
        u = understood()
        tr = latest_trace()
        traced = tr["functions"] if tr else {}
        tiles = []
        for f in g["functions"]:
            tiles.append({
                "id": f["id"], "name": f["name"], "qualname": f["qualname"], "file": f["file"],
                "kind": f["kind"], "lineno": f["lineno"], "lines": f.get("total_lines", 0),
                "ai_fraction": f.get("ai_fraction", 0.0), "agents": f.get("agents", {}),
                "last_time": f.get("last_time"),
                "fogged": is_fogged(f, u), "understood": is_understood(f, u),
                "traced_calls": traced.get(f["id"], 0) if fresh(tr, f["file"]) else 0,
            })
        recent = sorted((c for c in g.get("commits", {}).values() if c["ai"] and c.get("time")),
                        key=lambda c: -c["time"])[:6]
        changed_by_commit: dict[str, int] = {}
        for f in g["functions"]:
            for sha in {r[2] for r in f.get("blame", [])}:
                changed_by_commit[sha] = changed_by_commit.get(sha, 0) + 1
        return {
            "repo": g["repo"], "scanned_at": g["scanned_at"], "authorship": g.get("authorship"),
            "fog_threshold": FOG_THRESHOLD, "stats": debt_stats(g, u), "tiles": tiles,
            "recent_ai_commits": [{**{k: c[k] for k in ("sha", "short", "summary", "agent", "time", "author")},
                                   "tiles": changed_by_commit.get(c["sha"], 0)} for c in recent],
            "trace": {k: tr[k] for k in ("id", "command", "started_at", "event_count", "exit_code")} if tr else None,
            "errors": g.get("errors", []),
        }

    @app.get("/api/tile")
    def get_tile(id: str, entry: str | None = None):
        """`entry`: the route the reader has open, so "how the program gets here" follows it."""
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        u = understood()
        commits = g.get("commits", {})
        tr = trace_for(f)

        def ref(nid: str) -> dict:
            o = idx["fn"].get(nid)
            return {"id": nid, "name": o["qualname"] if o else nid.split("::")[-1], "file": nid.split("::")[0],
                    "on_map": o is not None, "fogged": is_fogged(o, u) if o else False}

        callers = {e["from"]: {**ref(e["from"]), "static": True, "lines": e["lines"], "traced": 0}
                   for e in idx["callers"].get(id, [])}
        callees = {e["to"]: {**ref(e["to"]), "static": True, "lines": e["lines"], "traced": 0}
                   for e in idx["callees"].get(id, [])}
        samples: list[dict] = []
        if tr:
            for e in tr["edges"]:
                if e["to"] == id:
                    callers.setdefault(e["from"], {**ref(e["from"]), "static": False, "lines": []})["traced"] = e["count"]
                if e["from"] == id:
                    callees.setdefault(e["to"], {**ref(e["to"]), "static": False, "lines": []})["traced"] = e["count"]
            exits = {}
            for ev in tr["events"]:
                if ev["kind"] != "call" and ev["fn"] == id:
                    exits[ev["call"]] = ev
            for ev in tr["events"]:
                if ev["kind"] == "call" and ev["fn"] == id:
                    x = exits.get(ev["i"])
                    samples.append({"event": ev["i"], "args": ev.get("args", {}),
                                    "exit": x["kind"] if x else None, "value": x.get("value") if x else None})
                    if len(samples) >= 3:
                        break

        used = {r[2] for r in f.get("blame", [])}
        evidence = {t["id"]: t for t in f.get("concepts", [])}
        return {
            **{k: v for k, v in f.items() if k not in ("own_lines",)},
            "fogged": is_fogged(f, u), "understood": is_understood(f, u),
            "commits": {s: commits[s] for s in used if s in commits},
            "concept_scores": [{**c, "line": evidence[c["id"]].get("line"), "source": evidence[c["id"]].get("source")}
                               for c in learner.projection(concept_ids(f), 4)],
            "concepts_checked": f.get("concepts_checked", False),
            "trace_stale": trace_stale(f),
            "route": [ref(nid) for nid in routes.path_to(g, repo, id, prefer=entry)],
            "origin": routes.origin(f, commits),
            "callers": sorted(callers.values(), key=lambda c: (-c["traced"], c["id"])),
            "callees": sorted(callees.values(), key=lambda c: (-c["traced"], c["id"])),
            "trace": {"id": tr["id"], "calls": tr["functions"].get(id, 0), "samples": samples,
                      "command": tr["command"]} if tr else None,
        }

    @app.get("/api/replay")
    def get_replay(id: str, call: int | None = None, trace: str | None = None):
        """One recorded call of `id`, as ordered steps for the replay animation."""
        g = graph()
        idx = index(g)
        if trace is not None:
            if not TRACE_NAME_RE.match(trace):
                raise HTTPException(400, "Bad trace name")
            tr = cache.get(store.traces_dir(repo) / f"{trace}.json")
        else:
            tr = latest_trace()
        if tr is None:
            raise HTTPException(404, "No recorded run yet. Run `fog trace -- pytest` first.")
        f0 = idx["fn"].get(id)
        if f0 is not None and not fresh(tr, f0["file"]):
            raise HTTPException(409, "This file changed after the last recorded run. Run `fog trace -- pytest` again.")
        calls = replay.calls_of(tr, id)
        if not calls:
            raise HTTPException(404, "This function was not called in the recorded run.")
        chosen = call if call is not None else replay.choose_call(calls)
        try:
            r = replay.build_replay(tr, chosen)
        except ValueError:
            raise HTTPException(400, "Not a call event")
        if r["root"]["fn"] != id:
            raise HTTPException(400, "That event is a call of a different function")
        return {
            "trace": {k: tr[k] for k in ("id", "command", "started_at")},
            "calls": calls,
            **r,
            "nodes": decorate_nodes(r, idx),
        }

    def decorate_nodes(r: dict, idx: dict) -> list[dict]:
        u = understood()
        nodes = []
        for n in r["nodes"]:
            f = idx["fn"].get(n["id"])
            nodes.append({
                **n,
                "name": f["qualname"] if f else n["id"].split("::")[-1],
                "file": n["id"].split("::")[0],
                "line": f["lineno"] if f else None,
                "on_map": f is not None,
                "fogged": is_fogged(f, u) if f else False,
            })
        return nodes

    # ------------------------------------------------------------ what-if replay
    def whatif_target(id: str, call: int):
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        tr = trace_for(f)
        if tr is None:
            raise HTTPException(409, "No recorded run of the current code. Run `fog trace -- pytest` again.")
        ev = tr["events"][call] if 0 <= call < len(tr["events"]) else None
        if ev is None or ev["kind"] != "call" or ev["fn"] != id:
            raise HTTPException(400, "That event is not a call of this function")
        end = replay.exit_index(tr["events"]).get(call)
        return f, idx, ev, (tr["events"][end] if end is not None else None)

    @app.get("/api/whatif")
    def get_whatif(id: str, call: int):
        f, idx, ev, _ = whatif_target(id, call)
        return whatif.options(f, idx, ev)

    @app.post("/api/whatif")
    def post_whatif(body: WhatIfRequest):
        f, idx, ev, ex = whatif_target(body.id, body.call)
        opts = whatif.options(f, idx, ev)
        if not opts["eligible"]:
            raise HTTPException(400, opts["reason"])
        try:
            res = whatif.run(repo, f, ev, ex, body.args)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:
            raise HTTPException(422, str(e))
        for side in ("baseline", "whatif"):
            res[side]["replay"]["nodes"] = decorate_nodes(res[side]["replay"], idx)
        return res

    def explain_target(id: str, call: int | None):
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        tr = trace_for(f)
        trace_id, call_event = explainer.resolve_call(f, tr, call)
        reader = reader_for(f)
        return f, idx, tr, reader, explainer.cache_path(repo, explainer.cache_key(f, trace_id, call_event, reader))

    def reader_for(f: dict) -> dict | None:
        """Coarse view of the learner for the explainer: it changes only when a concept
        crosses a band, so explanations are not regenerated after every answer."""
        profile = learner.load_profile()
        if not profile:
            return None
        mastery = learner.load_mastery()
        known, learning = [], []
        for cid in concept_ids(f):
            c = concepts.BY_ID.get(cid)
            p = learner.p_known(cid, profile, mastery)
            if c and p >= learner.THRESHOLD:
                known.append(c.label)
            elif c and p < 0.4:
                learning.append(c.label)
        return {"experience": profile.get("experience"), "style": profile.get("style"),
                "depth": profile.get("depth"), "known": known, "learning": learning}

    @app.get("/api/llm")
    def get_llm():
        """Which LLM would write explanations (nothing else needs one)."""
        return llm.status()

    @app.get("/api/explanation")
    def get_explanation(id: str, call: int | None = None):
        """A cached explanation, if one exists for this exact code and recorded run. Never calls the LLM."""
        _, _, _, _, path = explain_target(id, call)
        data = cache.get(path)
        if data is None:
            raise HTTPException(404, "Not explained yet")
        return data

    @app.post("/api/explain")
    def post_explain(body: ExplainRequest):
        f, idx, tr, reader, path = explain_target(body.id, body.call)
        if not body.refresh:
            data = cache.get(path)
            if data is not None:
                return data
        try:
            data = explainer.explain(f, idx, tr, body.call, reader)
        except explainer.ExplainError as e:
            raise HTTPException(502, str(e))
        store.write_json(path, data)
        return data

    def check_for(id: str, round: int = 0):
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        return g, f, questions.make_check(f, idx, trace_for(f), round)

    def concept_ids(f: dict) -> list[str]:
        return [c["id"] for c in f.get("concepts", [])]

    @app.get("/api/check")
    def get_check(id: str, round: int = 0):
        _, f, chk = check_for(id, round)
        n_opts = len(chk["questions"][0]["options"]) if chk["questions"] else 4
        return {**{k: chk.get(k) for k in ("available", "reason", "trace", "round", "pool",
                                           "tier", "needed", "partial", "partial_reason")},
                "predict": questions.public(chk["predict"]),
                "questions": [questions.public(q) for q in chk["questions"]],
                "concepts": learner.projection(concept_ids(f), n_opts),
                "threshold": learner.THRESHOLD}

    @app.post("/api/answer")
    def post_answer(body: AnswerRequest):
        _, f, chk = check_for(body.id, body.round)
        res = questions.grade(chk, body.qid, body.choice)
        if res is None:
            raise HTTPException(404, "Unknown question (the code or the recorded run changed). Reload the check.")
        q = next(x for x in ([chk["predict"]] if chk["predict"] else []) + chk["questions"] if x["qid"] == body.qid)
        changes = learner.observe(concept_ids(f), res["correct"], len(q["options"]), source="check", fn=f["id"])
        store.append_jsonl(store.answers_path(repo), {
            "t": int(time.time()), "fn": f["id"], "qid": body.qid, "kind": res["kind"],
            "predict": res["predict"], "correct": res["correct"], "trace": chk["trace"],
            "source_hash": source_hash(f), "concepts": concept_ids(f),
        })
        agent_refresh()
        return {**res, "concepts": changes}

    @app.post("/api/clear")
    def post_clear(body: ClearRequest):
        g, f, chk = check_for(body.id, body.round)
        if not chk["available"]:
            raise HTTPException(400, chk["reason"])
        results = [questions.grade(chk, q["qid"], body.answers.get(q["qid"], -1)) for q in chk["questions"]]
        wrong = sum(1 for r in results if not (r and r["correct"]))
        slips = questions.allowed_slips(chk)
        if wrong > slips:
            return {"cleared": False, "reason": "answers", "wrong": wrong, "allowed": slips,
                    "stats": debt_stats(g, understood())}
        low = learner.below_threshold(concept_ids(f))
        if low:
            # PRD: a tile clears only when every concept it uses is above the threshold
            return {"cleared": False, "reason": "concepts", "below": low, "threshold": learner.THRESHOLD,
                    "stats": debt_stats(g, understood())}
        with lock:
            state = store.load_state(repo)
            state["understood"][f["id"]] = {"at": int(time.time()), "source_hash": source_hash(f), "via": "check",
                                            "trace": chk["trace"], "tier": (chk.get("tier") or {}).get("tier"),
                                            "checks": len(results), "partial": bool(chk.get("partial"))}
            store.save_state(repo, state)
        agent_refresh()
        return {"cleared": True, "partial": bool(chk.get("partial")), "tier": chk.get("tier"),
                "stats": debt_stats(g, state["understood"])}

    # ------------------------------------------------------------ comprehension-aware agent (CLAUDE.md)
    def agent_refresh() -> None:
        """Keep the CLAUDE.md block in step with the learner model, once the developer has written it."""
        try:
            agent_profile.refresh(repo, graph(), understood())
        except OSError:
            pass  # a locked or read-only CLAUDE.md must never break answering

    @app.get("/api/agent-profile")
    def get_agent_profile():
        facts = agent_profile.build(graph(), understood())
        return {"available": facts is not None, "present": agent_profile.present(repo),
                "file": agent_profile.FILENAME, "markdown": agent_profile.render(facts) if facts else None}

    @app.post("/api/agent-profile")
    def post_agent_profile():
        facts = agent_profile.build(graph(), understood())
        if facts is None:
            raise HTTPException(400, "Set up your profile first, so there is something to tell Claude.")
        block = agent_profile.render(facts)
        agent_profile.write(repo, block)
        return {"available": True, "present": True, "file": agent_profile.FILENAME, "markdown": block}

    @app.delete("/api/agent-profile")
    def delete_agent_profile():
        agent_profile.remove(repo)
        return {"present": False}

    # ------------------------------------------------------------ you: profile, calibration
    @app.get("/api/profile")
    def get_profile():
        g = graph()
        in_repo: dict[str, int] = {}
        for f in g["functions"]:
            for cid in concept_ids(f):
                in_repo[cid] = in_repo.get(cid, 0) + 1
        profile, mastery = learner.load_profile(), learner.load_mastery()
        rows = []
        for c in concepts.catalog():
            m = mastery["concepts"].get(c["id"], {})
            rows.append({**c, "p": round(learner.p_known(c["id"], profile, mastery), 3),
                         "answers": m.get("n", 0), "correct": m.get("correct", 0), "in_repo": in_repo.get(c["id"], 0)})
        return {"profile": profile, "concepts": rows, "threshold": learner.THRESHOLD}

    @app.post("/api/profile")
    def post_profile(body: ProfileRequest):
        if body.experience not in learner.EXPERIENCE_PRIOR:
            raise HTTPException(400, "experience must be student, junior, mid or senior")
        known = {c.id for c in concepts.CATALOG}
        prev = learner.load_profile() or {}
        profile = {
            "experience": body.experience,
            "strong": [c for c in body.strong if c in known],
            "weak": [c for c in body.weak if c in known],
            "new": [c for c in body.new if c in known],
            "style": body.style, "depth": body.depth,
            "created_at": prev.get("created_at", int(time.time())), "updated_at": int(time.time()),
            "calibrated": prev.get("calibrated", False),
        }
        learner.save_profile(profile)
        agent_refresh()
        return profile

    def calibration_set() -> list[tuple[dict, dict]]:
        """Six real questions from this repo's recorded run, spread over as many concepts as possible."""
        g = graph()
        idx = index(g)
        tr = latest_trace()
        pool = []
        for f in sorted(g["functions"], key=lambda f: f["id"]):
            # calibration measures understanding of the product code: no tests, no unreadable options
            if not concept_ids(f) or f["file"].startswith("tests/") or f["name"].startswith("test_"):
                continue
            chk = questions.make_check(f, idx, trace_for(f))
            if not chk["available"]:
                continue
            cands = [x for x in ([chk["predict"]] if chk["predict"] else []) + chk["questions"]
                     if x["kind"] in ("return", "branch", "count") and max(len(o) for o in x["options"]) <= 48]
            if cands:
                pool.append((f, min(cands, key=lambda x: ("branch", "return", "count").index(x["kind"]))))
        chosen: list[tuple[dict, dict]] = []
        covered: set[str] = set()
        while pool and len(chosen) < 6:
            f, q = max(pool, key=lambda fq: (len(set(concept_ids(fq[0])) - covered), fq[1]["kind"] == "branch"))
            pool.remove((f, q))
            chosen.append((f, q))
            covered |= set(concept_ids(f))
        return chosen

    @app.get("/api/calibration")
    def get_calibration():
        out = []
        for f, q in calibration_set():
            labels = [concepts.BY_ID[c].label for c in concept_ids(f) if c in concepts.BY_ID]
            out.append({**questions.public(q), "fn": f["id"], "file": f["file"], "concepts": labels})
        return {"questions": out}

    @app.post("/api/calibration")
    def post_calibration(body: CalibrationRequest):
        g = graph()
        idx = index(g)
        tr = latest_trace()
        results = []
        for a in body.answers:
            f = idx["fn"].get(a.id)
            if f is None:
                continue
            chk = questions.make_check(f, idx, trace_for(f))
            res = questions.grade(chk, a.qid, a.choice)
            if res is None:
                continue
            q = next(x for x in ([chk["predict"]] if chk["predict"] else []) + chk["questions"] if x["qid"] == a.qid)
            changes = learner.observe(concept_ids(f), res["correct"], len(q["options"]), source="calibration", fn=f["id"])
            results.append({**res, "fn": f["id"], "concepts": changes})
        profile = learner.load_profile()
        if profile is not None:
            profile["calibrated"] = True
            learner.save_profile(profile)
        agent_refresh()
        return {"results": results}

    @app.get("/api/commit")
    def get_commit(sha: str):
        g = graph()
        c = g.get("commits", {}).get(sha)
        if c is None:
            raise HTTPException(404, "Commit not in the current blame")
        tiles = [f["id"] for f in g["functions"] if any(r[2] == sha for r in f.get("blame", []))]
        return {"commit": c, "tiles": tiles}

    @app.get("/api/routes")
    def get_routes():
        """Where the code starts: entry points, each with how much of its route is under fog."""
        g = graph()
        u = understood()
        found = routes.entries(g, repo, lambda f: is_fogged(f, u))
        return {"entries": [{k: v for k, v in e.items() if k != "tree"} for e in found]}

    @app.get("/api/route")
    def get_route(id: str):
        """The call tree below one entry point, in call order."""
        g = graph()
        if id not in index(g)["fn"]:
            raise HTTPException(404, "No such tile")
        u = understood()
        return {"id": id, "tree": routes.tree_for(g, id, lambda f: is_fogged(f, u))}

    @app.post("/api/understood")
    def mark_understood(body: TileRef):
        g = graph()
        f = index(g)["fn"].get(body.id)
        if f is None:
            raise HTTPException(404, "No such tile")
        with lock:
            state = store.load_state(repo)
            state["understood"][body.id] = {"at": int(time.time()), "source_hash": source_hash(f), "via": "manual"}
            store.save_state(repo, state)
        agent_refresh()
        return {"stats": debt_stats(g, state["understood"])}

    @app.delete("/api/understood")
    def unmark_understood(id: str):
        g = graph()
        with lock:
            state = store.load_state(repo)
            state["understood"].pop(id, None)
            store.save_state(repo, state)
        agent_refresh()
        return {"stats": debt_stats(g, state["understood"])}

    @app.get("/api/traces")
    def list_traces():
        out = []
        for p in trace_files():
            t = cache.get(p)
            if t:
                out.append({k: t.get(k) for k in ("id", "command", "started_at", "event_count", "truncated", "exit_code", "wall_ms")})
        return out

    @app.get("/api/traces/{name}")
    def get_trace(name: str):
        if not TRACE_NAME_RE.match(name):
            raise HTTPException(400, "Bad trace name")
        t = cache.get(store.traces_dir(repo) / f"{name}.json")
        if t is None:
            raise HTTPException(404, "No such trace")
        return JSONResponse(t)

    # ------------------------------------------------------------ web app
    if (WEB_DIR / "index.html").exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    else:
        @app.get("/")
        def not_built():
            return JSONResponse({"error": "Web app not built. Run: npm --prefix web install && npm --prefix web run build"}, 503)

    return app


def serve(repo: Path, host: str = "127.0.0.1", port: int = 4242, open_browser: bool = True) -> None:
    import uvicorn

    app = create_app(repo)
    url = f"http://localhost:{port}"
    print(f"Fog of War: serving {repo.name} at {url}  (Ctrl+C to stop)")
    if not (WEB_DIR / "index.html").exists():
        print("  web app not built yet: npm --prefix web install && npm --prefix web run build")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
