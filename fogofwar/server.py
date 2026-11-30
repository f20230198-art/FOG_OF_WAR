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

from . import explainer, questions, replay, store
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
            idx = g["_index"] = {"fn": {f["id"]: f for f in g["functions"]}, "callers": callers, "callees": callees}
        return idx

    def trace_files() -> list[Path]:
        d = store.traces_dir(repo)
        return sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if d.exists() else []

    def latest_trace() -> dict | None:
        files = trace_files()
        return cache.get(files[0]) if files else None

    def understood() -> dict:
        return store.load_state(repo)["understood"]

    # ------------------------------------------------------------ routes
    @app.get("/api/health")
    def health():
        return {"ok": True, "repo": repo.name}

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
                "traced_calls": traced.get(f["id"], 0),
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
    def get_tile(id: str):
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        u = understood()
        commits = g.get("commits", {})
        tr = latest_trace()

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
        return {
            **{k: v for k, v in f.items() if k not in ("own_lines",)},
            "fogged": is_fogged(f, u), "understood": is_understood(f, u),
            "commits": {s: commits[s] for s in used if s in commits},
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
        return {
            "trace": {k: tr[k] for k in ("id", "command", "started_at")},
            "calls": calls,
            **r,
            "nodes": nodes,
        }

    def explain_target(id: str, call: int | None):
        g = graph()
        idx = index(g)
        f = idx["fn"].get(id)
        if f is None:
            raise HTTPException(404, "No such tile")
        tr = latest_trace()
        trace_id, call_event = explainer.resolve_call(f, tr, call)
        return f, idx, tr, explainer.cache_path(repo, explainer.cache_key(f, trace_id, call_event))

    @app.get("/api/explanation")
    def get_explanation(id: str, call: int | None = None):
        """A cached explanation, if one exists for this exact code and recorded run. Never calls the LLM."""
        _, _, _, path = explain_target(id, call)
        data = cache.get(path)
        if data is None:
            raise HTTPException(404, "Not explained yet")
        return data

    @app.post("/api/explain")
    def post_explain(body: ExplainRequest):
        f, idx, tr, path = explain_target(body.id, body.call)
        if not body.refresh:
            data = cache.get(path)
            if data is not None:
                return data
        try:
            data = explainer.explain(f, idx, tr, body.call)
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
        return g, f, questions.make_check(f, idx, latest_trace(), round)

    @app.get("/api/check")
    def get_check(id: str, round: int = 0):
        _, _, chk = check_for(id, round)
        return {**{k: chk.get(k) for k in ("available", "reason", "trace", "round", "pool")},
                "predict": questions.public(chk["predict"]),
                "questions": [questions.public(q) for q in chk["questions"]]}

    @app.post("/api/answer")
    def post_answer(body: AnswerRequest):
        _, f, chk = check_for(body.id, body.round)
        res = questions.grade(chk, body.qid, body.choice)
        if res is None:
            raise HTTPException(404, "Unknown question (the code or the recorded run changed). Reload the check.")
        store.append_jsonl(store.answers_path(repo), {
            "t": int(time.time()), "fn": f["id"], "qid": body.qid, "kind": res["kind"],
            "predict": res["predict"], "correct": res["correct"], "trace": chk["trace"],
            "source_hash": source_hash(f),
        })
        return res

    @app.post("/api/clear")
    def post_clear(body: ClearRequest):
        g, f, chk = check_for(body.id, body.round)
        if not chk["available"]:
            raise HTTPException(400, chk["reason"])
        results = [questions.grade(chk, q["qid"], body.answers.get(q["qid"], -1)) for q in chk["questions"]]
        if not all(r and r["correct"] for r in results):
            return {"cleared": False, "stats": debt_stats(g, understood())}
        with lock:
            state = store.load_state(repo)
            state["understood"][f["id"]] = {"at": int(time.time()), "source_hash": source_hash(f), "via": "check",
                                            "trace": chk["trace"]}
            store.save_state(repo, state)
        return {"cleared": True, "stats": debt_stats(g, state["understood"])}

    @app.get("/api/commit")
    def get_commit(sha: str):
        g = graph()
        c = g.get("commits", {}).get(sha)
        if c is None:
            raise HTTPException(404, "Commit not in the current blame")
        tiles = [f["id"] for f in g["functions"] if any(r[2] == sha for r in f.get("blame", []))]
        return {"commit": c, "tiles": tiles}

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
        return {"stats": debt_stats(g, state["understood"])}

    @app.delete("/api/understood")
    def unmark_understood(id: str):
        g = graph()
        with lock:
            state = store.load_state(repo)
            state["understood"].pop(id, None)
            store.save_state(repo, state)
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
