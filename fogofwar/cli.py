"""`fog` command line: init, trace, tag, profile, open, and the Claude Code commands
(hook, status, check, answer, clear)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import __version__, store


def _repo(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise SystemExit(f"fog: {p} is not a directory")
    return p


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


# ------------------------------------------------------------------ init

def cmd_init(args: argparse.Namespace) -> int:
    from .graph import build_graph, debt_stats

    repo = _repo(args.path)
    store.ensure_fog_dir(repo)
    if store.ensure_gitignored(repo):
        print("added .fog/ to .gitignore")
    g = build_graph(repo)
    store.write_json(store.graph_path(repo), g)

    stats = debt_stats(g, store.load_state(repo)["understood"])
    agents: dict[str, int] = {}
    for f in g["functions"]:
        for a, n in f.get("agents", {}).items():
            agents[a] = agents.get(a, 0) + n
    print(f"scanned {repo.name}: {len(g['modules'])} modules, {len(g['classes'])} classes, "
          f"{len(g['functions'])} functions, {len(g['edges'])} call edges")
    if g["authorship"] == "git":
        ai_commits = sum(1 for c in g["commits"].values() if c["ai"])
        by_agent = ", ".join(f"{a} {n}" for a, n in sorted(agents.items(), key=lambda kv: -kv[1])) or "none"
        print(f"authorship: {len(g['commits'])} commits in blame, {ai_commits} by AI agents "
              f"(AI lines by agent: {by_agent})")
    else:
        print("authorship: not a git repo (or no commits yet), so no lines can be attributed to AI")
    t = g.get("tagger", {})
    tagged = sum(1 for f in g["functions"] if f.get("concepts"))
    print(f"concepts: {tagged} of {len(g['functions'])} functions tagged by static analysis"
          + (", MiniLM suggested candidates for each" if t.get("embeddings") else " (install fastembed for MiniLM candidates)")
          + (f"; {t['llm_pending']} unsure, run `fog tag` to confirm them with the LLM" if t.get("llm_pending") else ""))
    print(f"fog: {stats['fogged_tiles']} of {stats['tiles']} tiles fogged, "
          f"comprehension debt {_pct(stats['debt'])} ({stats['fog_lines']}/{stats['total_lines']} lines)")
    for e in g["errors"][:5]:
        print(f"  skipped {e['file']}: {e['error']}")
    print(f"wrote {store.graph_path(repo)}")
    return 0


# ------------------------------------------------------------------ trace

def cmd_trace(args: argparse.Namespace, command: list[str]) -> int:
    repo = _repo(args.path)
    if not command:
        raise SystemExit("usage: fog trace [path] -- <command>   e.g. fog trace . -- pytest -q")
    store.ensure_fog_dir(repo)
    store.ensure_gitignored(repo)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = store.traces_dir(repo) / f"{stamp}.json"
    n = 1
    while out.exists():
        n += 1
        out = store.traces_dir(repo) / f"{stamp}-{n}.json"
    proc = subprocess.run(
        [sys.executable, "-m", "fogofwar._trace_boot", str(repo), str(out), str(args.max_events), "--", *command],
        cwd=repo,
    )
    data = store.read_json(out)
    if data is None:
        print(f"fog trace: the command exited ({proc.returncode}) before a trace could be written", file=sys.stderr)
        return proc.returncode or 1
    print(f"\nfog trace: {data['event_count']} events from {len(data['functions'])} functions "
          f"({sum(data['functions'].values())} calls, {len(data['edges'])} caller->callee edges)"
          + (f", capped at {data['max_events']} events" if data["truncated"] else ""))
    print(f"fog trace: command exited {data['exit_code']}; wrote {out}")
    return 0


# ------------------------------------------------------------------ tag

def cmd_tag(args: argparse.Namespace) -> int:
    from . import llm, tagger
    from .server import load_env

    repo = _repo(args.path)
    load_env(repo)
    g = store.read_json(store.graph_path(repo))
    if g is None:
        raise SystemExit(f"fog: no map for {repo.name} yet. Run `fog init {args.path}` first.")
    if not llm.backends():
        raise SystemExit("fog tag: no LLM available. Log in to Claude Code (`claude`), or set GEMINI_API_KEY in .env.")
    s = tagger.run_llm(repo, g, only_ai=not args.all, limit=args.limit)
    tagger.merge_llm(repo, g)
    store.write_json(store.graph_path(repo), g)
    if not s["functions"]:
        print("fog tag: every unsure function already has a verdict for its current code")
        return 0
    print(f"fog tag: {s['functions']} functions checked via {s['backend'] or 'no backend'} ({s['model']}); "
          f"{s['added']} tags confirmed with a cited line, {s['rejected']} claims rejected by the checker"
          + (f", {s['failed']} functions failed" if s["failed"] else ""))
    print(f"fog tag: {s['input_tokens']} input / {s['output_tokens']} output tokens; wrote {tagger.cache_path(repo)}")
    return 0 if not s["failed"] else 1


# ------------------------------------------------------------------ profile (CLAUDE.md)

def cmd_profile(args: argparse.Namespace) -> int:
    from . import agent_profile

    repo = _repo(args.path)
    if args.remove:
        print("removed the Fog of War block from CLAUDE.md" if agent_profile.remove(repo)
              else "CLAUDE.md has no Fog of War block")
        return 0
    g = store.read_json(store.graph_path(repo))
    if g is None:
        raise SystemExit(f"fog: no map for {repo.name} yet. Run `fog init {args.path}` first.")
    facts = agent_profile.build(g, store.load_state(repo)["understood"])
    if facts is None:
        raise SystemExit("fog profile: no learner profile yet. Run `fog open`, answer the onboarding, then try again.")
    block = agent_profile.render(facts)
    if not args.write:
        print(block)
        print("\n(preview only; `fog profile --write` puts this in CLAUDE.md and keeps it updated as you learn)")
        return 0
    p = agent_profile.write(repo, block)
    print(f"wrote the Fog of War block to {p}; it refreshes after every answer while `fog open` runs")
    return 0


# ------------------------------------------------------------------ Claude Code: hook and /fog

def _choice(s: str) -> int:
    s = s.strip()
    if len(s) == 1 and s.isalpha():
        return ord(s.upper()) - ord("A")
    return int(s)


def _dump(data) -> None:
    print(json.dumps(data, indent=1, ensure_ascii=False))


def cmd_status(args: argparse.Namespace) -> int:
    from . import hook
    st = hook.status(_repo(args.path), args.limit)
    if args.json:
        _dump(st)
        return 0
    s = st["stats"]
    print(f"{st['repo']}: comprehension debt {_pct(s['debt'])}, {s['fogged_tiles']} of {s['tiles']} functions under fog")
    for r in st["fogged"]:
        tag = "  just written by Claude" if r["just_written"] else ""
        print(f"  {r['id']}  ({r['lines']} lines, {_pct(r['ai_fraction'])} AI){tag}")
    if st["fogged_total"] > len(st["fogged"]):
        print(f"  ... and {st['fogged_total'] - len(st['fogged'])} more")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    from . import hook
    _dump(hook.check(_repo(args.repo), args.tile, args.round))
    return 0


def cmd_answer(args: argparse.Namespace) -> int:
    from . import hook
    _dump(hook.answer(_repo(args.repo), args.tile, args.qid, _choice(args.choice), args.round))
    return 0


def cmd_clear(args: argparse.Namespace) -> int:
    from . import hook
    answers = {}
    for a in args.answers:
        qid, _, ch = a.partition("=")
        answers[qid] = _choice(ch)
    _dump(hook.clear(_repo(args.repo), args.tile, answers, args.round))
    return 0


# ------------------------------------------------------------------ PR receipt

def cmd_receipt(args: argparse.Namespace) -> int:
    from . import receipt
    repo = _repo(args.path)
    if args.post and args.no_gh:
        raise SystemExit("fog receipt: --post needs gh")
    try:
        b = receipt.build(repo, pr=args.pr, base=args.base, use_gh=not args.no_gh)
    except receipt.ReceiptError as e:
        raise SystemExit(f"fog receipt: {e}")
    for w in b["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    if args.json:
        _dump(b)
        return 0
    if not args.post:
        print(receipt.render({b["person"]["login"]: b["person"]}, b["pr"]))
        print(f"(preview against {b['base']}; `fog receipt --post` adds your part to the PR comment)", file=sys.stderr)
        return 0
    try:
        url = receipt.post(repo, b)
    except receipt.ReceiptError as e:
        raise SystemExit(f"fog receipt: {e}")
    print(f"posted your part of the Understanding Receipt: {url}")
    return 0


# ------------------------------------------------------------------ open

def cmd_open(args: argparse.Namespace) -> int:
    repo = _repo(args.path)
    if not store.graph_path(repo).exists():
        raise SystemExit(f"fog: no map for {repo.name} yet. Run `fog init {args.path}` first.")
    from .server import serve
    serve(repo, host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


# ------------------------------------------------------------------ main

def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        argv, command = argv[:i], argv[i + 1:]

    ap = argparse.ArgumentParser(prog="fog", description="Fog of War: see which parts of your codebase you understand.")
    ap.add_argument("--version", action="version", version=f"fog {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="scan the repo and build the map (.fog/graph.json)")
    p.add_argument("path", nargs="?", default=".")

    p = sub.add_parser("trace", help="run a command under the tracer: fog trace [path] -- pytest -q")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--max-events", type=int, default=5000)

    p = sub.add_parser("tag", help="confirm unsure concept tags with the LLM (cached per function)")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--all", action="store_true", help="include functions with no AI-written lines")
    p.add_argument("--limit", type=int, default=None, help="at most this many functions")

    p = sub.add_parser("profile", help="tell Claude Code how to write code you can follow (CLAUDE.md)")
    p.add_argument("path", nargs="?", default=".")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--write", action="store_true", help="write or update the block in CLAUDE.md")
    g.add_argument("--remove", action="store_true", help="take the block out of CLAUDE.md")

    p = sub.add_parser("hook", help="Claude Code PostToolUse hook: reads the event on stdin (used by the plugin)")
    p = sub.add_parser("_rebuild")  # internal: the hook's background rebuild
    p.add_argument("path")

    p = sub.add_parser("status", help="debt and the fogged functions, newest Claude edits first")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--json", action="store_true")
    p.add_argument("--limit", type=int, default=10)
    for name, hlp in (("check", "questions for one fogged function (no answers)"),
                      ("answer", "grade one answer: fog answer <tile> <qid> <A|B|C|D>"),
                      ("clear", "try to lift the fog: fog clear <tile> <qid>=<A..D> <qid>=<A..D>")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("tile")
        if name == "answer":
            p.add_argument("qid")
            p.add_argument("choice")
        if name == "clear":
            p.add_argument("answers", nargs="+")
        p.add_argument("--round", type=int, default=0)
        p.add_argument("--repo", default=".")

    p = sub.add_parser("mcp", help="MCP server (stdio) for Cursor, Codex, OpenCode and other agents")
    p.add_argument("path", nargs="?", default=None)

    p = sub.add_parser("receipt", help="Understanding Receipt for a PR (preview; --post to comment via gh)")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--pr", type=int, default=None, help="PR number (default: the PR for this branch)")
    p.add_argument("--base", default=None, help="compare against this ref instead of the PR's base")
    p.add_argument("--post", action="store_true", help="create or update the receipt comment on the PR")
    p.add_argument("--json", action="store_true")
    p.add_argument("--no-gh", action="store_true", help="work offline: needs --base, cannot post")

    p = sub.add_parser("open", help="serve the map at http://localhost:4242")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--port", type=int, default=4242)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--no-browser", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "trace":
        return cmd_trace(args, command)
    if args.cmd == "tag":
        return cmd_tag(args)
    if args.cmd == "profile":
        return cmd_profile(args)
    if args.cmd == "hook":
        from .hook import main_hook
        return main_hook()
    if args.cmd == "_rebuild":
        from .hook import rebuild
        rebuild(Path(args.path))
        return 0
    if args.cmd == "mcp":
        from .mcp_server import main as mcp_main
        mcp_main(args.path)
        return 0
    if args.cmd == "receipt":
        return cmd_receipt(args)
    if args.cmd in ("status", "check", "answer", "clear"):
        return {"status": cmd_status, "check": cmd_check, "answer": cmd_answer, "clear": cmd_clear}[args.cmd](args)
    return cmd_open(args)


if __name__ == "__main__":
    sys.exit(main())
