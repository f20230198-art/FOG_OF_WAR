"""`fog` command line: init, trace, open."""

from __future__ import annotations

import argparse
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
    return cmd_open(args)


if __name__ == "__main__":
    sys.exit(main())
