"""Fog of War over MCP, for Cursor, Codex, OpenCode or any MCP client.

  fog mcp [path]          # stdio server; the client starts it in your project

Tools:
  fog_status       comprehension debt and the fogged functions, newest AI edits first
  report_change    an agent reports lines it just wrote; they are fogged like Claude Code's
  get_profile      what this developer knows and is learning, as instructions for the agent
  explain_for_me   a verified explanation if one is cached, else a grounded brief (code with
                   line numbers, real recorded values, the developer's profile) for the
                   calling agent to explain from, so no second LLM is needed

Everything runs locally against the repo's .fog/ folder and ~/.fogofwar.
"""

from __future__ import annotations

import glob
import hashlib
import os
from pathlib import Path

import logging

from mcp.server.mcpserver import MCPServer

from . import agent_profile, concepts, edits, hook, learner, replay, store
from .scanner import file_sha1

server = MCPServer(
    "fog-of-war",
    instructions=(
        "Fog of War tracks which code this developer actually understands. After you write or change Python "
        "code in this repo, call report_change. Before explaining code, call get_profile (or explain_for_me "
        "for one function) and follow it: skip what they know, explain what they are learning."
    ),
)


def _repo() -> Path:
    start = Path(os.environ.get("FOG_REPO") or os.getcwd()).resolve()
    repo = hook.find_repo(start)
    if repo is None:
        raise ValueError(f"No Fog of War map at or above {start}. Run `fog init` in the repo first.")
    return repo


def _graph(repo: Path) -> dict:
    g = store.read_json(store.graph_path(repo))
    if g is None:
        raise ValueError("No map yet. Run `fog init`.")
    return g


def _find(g: dict, function: str) -> dict:
    fns = g["functions"]
    exact = [f for f in fns if f["id"] == function]
    if exact:
        return exact[0]
    hits = [f for f in fns if function in (f["qualname"], f["name"]) or f["id"].endswith("::" + function)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ValueError(f"No function called {function!r}. Use an id like path/to/file.py::name.")
    raise ValueError("Several functions match: " + ", ".join(f["id"] for f in hits[:8]) + ". Pass the full id.")


@server.tool()
def fog_status(limit: int = 10) -> str:
    """Comprehension debt for this repo and the fogged functions, newest AI edits first."""
    st = hook.status(_repo(), limit)
    s = st["stats"]
    out = [f"{st['repo']}: comprehension debt {s['debt'] * 100:.0f}% "
           f"({s['fogged_tiles']} of {s['tiles']} functions are AI-written and not yet understood)."]
    for r in st["fogged"]:
        tag = ", just written by an agent" if r["just_written"] else ""
        out.append(f"- {r['id']} ({r['lines']} lines{tag})")
    return "\n".join(out)


@server.tool()
def report_change(file_path: str, new_text: str, agent: str = "Cursor") -> str:
    """Call after you write or edit a Python file. `new_text` is the code you wrote (the new
    function or the replacement text). Those lines count as AI-written and are fogged until the
    developer shows they understand them."""
    repo = _repo()
    p = Path(file_path)
    p = (p if p.is_absolute() else repo / p).resolve()
    if p.suffix != ".py":
        return "Fog of War only tracks Python files; nothing recorded."
    try:
        rel = p.relative_to(repo).as_posix()
    except ValueError:
        return f"{file_path} is outside the repo at {repo}; nothing recorded."
    added = edits.record(repo, rel, new_text.split("\n"), agent=agent.strip()[:40] or "AI agent")
    hook.start_rebuild(repo, in_process=True)
    return (f"Recorded {added} new line fingerprints in {rel} as written by {agent}. The map rebuilds in the "
            "background; those functions are fogged until the developer clears them (`fog open` or /fog).")


@server.tool()
def get_profile() -> str:
    """What this developer knows and is still learning, with instructions for writing and explaining code
    they can follow."""
    repo = _repo()
    facts = agent_profile.build(_graph(repo), store.load_state(repo)["understood"])
    if facts is None:
        return "This developer has not set up a Fog of War profile yet (`fog open`, then the onboarding)."
    block = agent_profile.render(facts)
    return "\n".join(ln for ln in block.split("\n") if not ln.startswith("<!-- fog-of-war"))


def _cached_explanation(repo: Path, fn: dict) -> dict | None:
    h = hashlib.sha1(fn["source"].encode()).hexdigest()[:16]
    best = None
    for p in glob.glob(str(store.fog_dir(repo) / "explanations" / "*.json")):
        d = store.read_json(Path(p)) or {}
        if d.get("fn") == fn["id"] and d.get("source_hash") == h and (best is None or d["created_at"] > best["created_at"]):
            best = d
    return best


@server.tool()
def explain_for_me(function: str) -> str:
    """Explain one function to this developer. Pass its id (path/to/file.py::qualname) or its name.
    Returns a verified explanation if Fog of War has one for the current code; otherwise a grounded
    brief with the code, real recorded values and the developer's profile to explain from."""
    repo = _repo()
    g = _graph(repo)
    fn = _find(g, function)
    cached = _cached_explanation(repo, fn)
    if cached:
        e = cached["explanation"]
        out = [f"Verified explanation of {fn['id']} (every cited line and value was checked):", "", e.get("summary", "")]
        for k, st in enumerate(e.get("steps", []), 1):
            cite = f" (lines {', '.join(map(str, st['lines']))})" if st.get("lines") else ""
            out.append(f"{k}. {st.get('title', '')}{cite}: {st.get('text', '')}")
        if (e.get("example") or {}).get("text"):
            out += ["", "In the recorded run: " + e["example"]["text"]]
        return "\n".join(out)

    lines = fn["source"].split("\n")
    out = [f"Brief for explaining {fn['id']} to this developer. Use only what is below; cite line numbers.", "",
           f"Code ({fn['file']}, lines {fn['start']}-{fn['end']}):"]
    out += [f"{fn['start'] + i:>5}  {ln}" for i, ln in enumerate(lines)]
    traces = sorted(store.traces_dir(repo).glob("*.json"), key=lambda p: p.stat().st_mtime)
    tr = store.read_json(traces[-1]) if traces else None
    if tr and tr.get("files", {}).get(fn["file"]) == file_sha1(repo / fn["file"]):
        calls = replay.calls_of(tr, fn["id"], limit=3)
        if calls:
            out += ["", f"Real recorded calls (from `{' '.join(tr['command'])}`):"]
            for c in calls:
                args = ", ".join(f"{k}={v}" for k, v in c["args"].items())
                out.append(f"- {fn['qualname']}({args}) {c.get('exit') or 'ran'} {c.get('value') or ''}".rstrip())
    else:
        out += ["", "No recorded run of the current code; describe behaviour from the code only."]
    profile = learner.load_profile()
    ids = sorted({t["id"] for t in fn.get("concepts", [])})
    if profile and ids:
        scores = learner.projection(ids, 4)
        knows = [s["label"] for s in scores if s["p"] >= learner.THRESHOLD]
        learning = [f"{s['label']} ({s['p']:.2f})" for s in scores if s["p"] < learner.THRESHOLD]
        out += ["", f"This developer is {profile.get('experience', 'a developer')}-level and prefers "
                f"{profile.get('style', 'code-first')} explanations."]
        if knows:
            out.append("Already knows (skip): " + ", ".join(knows) + ".")
        if learning:
            out.append("Still learning (explain at the line where it is used): " + ", ".join(learning) + ".")
    elif ids:
        out += ["", "Concepts used: " + ", ".join(concepts.BY_ID[i].label for i in ids if i in concepts.BY_ID) + "."]
    out += ["", "Afterwards they can clear the fog with /fog or in `fog open`, where the questions are graded "
            "from the recorded run."]
    return "\n".join(out)


def main(path: str | None = None) -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)  # the in-process API client logs every request
    if path:
        os.environ["FOG_REPO"] = str(Path(path).resolve())
    server.run("stdio")


if __name__ == "__main__":
    main()
