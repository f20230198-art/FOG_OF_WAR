"""Who (or what) wrote each line: `git blame --line-porcelain` + commit trailers.

A line is AI-written when the commit that last touched it either
  * carries a `Co-Authored-By:` trailer naming an AI agent (Claude, Cursor,
    Codex, Copilot, Devin), or
  * was authored by a known agent bot account.

Patterns are deliberately specific (emails, bot handles, product names) so a
human called Devin or Claude is not mistaken for an agent.
"""

from __future__ import annotations

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import edits

ZERO_SHA = "0" * 40

# (agent label, regex matched against "name <email>" of a co-author trailer or commit author)
AGENT_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("Claude Code", re.compile(
        r"@anthropic\.com|\bclaude\[bot\]|^claude(\s+(code|opus|sonnet|haiku|fable)\b.*)?\s*<", re.I)),
    ("Cursor", re.compile(r"@cursor\.(com|sh)|\bcursor\[bot\]|^cursor(\s+agent)?\s*<", re.I)),
    ("Codex", re.compile(r"codex", re.I)),
    ("Copilot", re.compile(r"copilot", re.I)),
    ("Devin", re.compile(r"devin-ai|@devin\.ai|^devin(\s+ai)?\s*<|\bdevin\[bot\]", re.I)),
]

CO_AUTHOR_RE = re.compile(r"^\s*co-authored-by:\s*(.+?)\s*$", re.I | re.M)


def detect_agent(identity: str) -> str | None:
    """`identity` is "Name <email>". Returns the agent label or None for humans."""
    for label, pat in AGENT_PATTERNS:
        if pat.search(identity):
            return label
    return None


def _git(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, capture_output=True, check=True,
        input=stdin.encode() if stdin is not None else None,
    ).stdout.decode("utf-8", "replace")


def is_git_repo(root: Path) -> bool:
    try:
        return _git(root, "rev-parse", "--is-inside-work-tree").strip() == "true"
    except (OSError, subprocess.CalledProcessError):
        return False


def repo_info(root: Path) -> dict:
    info = {"name": root.resolve().name, "root": str(root.resolve()), "is_git": is_git_repo(root)}
    if info["is_git"]:
        try:
            info["head"] = _git(root, "rev-parse", "HEAD").strip()
            info["branch"] = _git(root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        except subprocess.CalledProcessError:
            info["head"] = None  # repo without commits yet
    return info


HEADER_RE = re.compile(r"^([0-9a-f]{40}) \d+ (\d+)")


def blame_file(root: Path, rel: str) -> dict | None:
    """{"lines": {final line number: commit sha}}. Uncommitted lines map to ZERO_SHA."""
    try:
        out = _git(root, "blame", "--line-porcelain", "--", rel)
    except subprocess.CalledProcessError:
        return None  # untracked file or no commits
    lines: dict[int, str] = {}
    for row in out.split("\n"):
        m = HEADER_RE.match(row)
        if m:
            lines[int(m.group(2))] = m.group(1)
    return {"lines": lines}


def commit_details(root: Path, shas: list[str]) -> dict[str, dict]:
    """Author, time, subject and AI detection for each commit."""
    out: dict[str, dict] = {}
    real = [s for s in shas if s != ZERO_SHA]
    if real:
        fmt = "%H%x1f%an%x1f%ae%x1f%at%x1f%s%x1f%B%x1e"
        raw = _git(root, "log", "--no-walk=unsorted", "--stdin", f"--format={fmt}", stdin="\n".join(real) + "\n")
        for rec in raw.split("\x1e"):
            rec = rec.strip("\n")
            if not rec:
                continue
            sha, an, ae, at, subject, body = (rec.split("\x1f") + [""] * 6)[:6]
            coauthors = CO_AUTHOR_RE.findall(body)
            agent = None
            via = None
            for ca in coauthors:
                agent = detect_agent(ca)
                if agent:
                    via = "co-author trailer"
                    break
            if agent is None:
                agent = detect_agent(f"{an} <{ae}>")
                if agent:
                    via = "agent account"
            out[sha] = {
                "sha": sha, "short": sha[:7], "author": an, "email": ae,
                "time": int(at) if at.isdigit() else None, "summary": subject,
                "coauthors": coauthors, "ai": agent is not None, "agent": agent, "via": via,
            }
    if ZERO_SHA in shas:
        out[ZERO_SHA] = {
            "sha": ZERO_SHA, "short": "uncommitted", "author": "Not committed yet", "email": "",
            "time": None, "summary": "Working tree changes", "coauthors": [], "ai": False,
            "agent": None, "via": None,
        }
    return out


def _runs(start: int, end: int, line_sha: dict[int, str]) -> list[list]:
    """Compress per-line shas into [first_line, last_line, sha] runs."""
    runs: list[list] = []
    for n in range(start, end + 1):
        sha = line_sha.get(n)
        if sha is None:
            continue
        if runs and runs[-1][2] == sha and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n, sha])
    return runs


def annotate(root: Path, graph: dict) -> dict:
    """Add `commits` to the graph and authorship fields to every function."""
    root = root.resolve()
    info = repo_info(root)
    graph["repo"] = info
    files = sorted({f["file"] for f in graph["functions"]})
    blames: dict[str, dict | None] = {}
    if info["is_git"] and info.get("head"):
        with ThreadPoolExecutor(max_workers=8) as pool:
            for rel, res in zip(files, pool.map(lambda r: blame_file(root, r), files)):
                blames[rel] = res
    used = sorted({sha for b in blames.values() if b for sha in b["lines"].values()})
    commits = commit_details(root, used) if used else {}
    graph["commits"] = commits
    graph["authorship"] = "git" if blames else "unavailable"
    pending = edits.load(root)  # agent lines written but not committed yet (Claude Code hook)

    for f in graph["functions"]:
        b = blames.get(f["file"])
        own = f["own_lines"]
        f["total_lines"] = len(own)
        if not b:
            f.update(ai_lines=0, ai_fraction=0.0, agents={}, authors=[], last_time=None,
                     uncommitted_lines=len(own) if info["is_git"] else 0, agent_uncommitted_lines=0, blame=[])
            continue
        mine = pending.get(f["file"])
        src = f["source"].split("\n")
        line_sha = b["lines"]
        agents: dict[str, int] = {}
        authors: dict[str, int] = {}
        ai = uncommitted = agent_uncommitted = 0
        last = None
        for n in own:
            c = commits.get(line_sha.get(n, ""), None)
            if c is None:
                continue
            if c["sha"] == ZERO_SHA:
                uncommitted += 1
                text = src[n - f["start"]] if 0 <= n - f["start"] < len(src) else ""
                who = mine["lines"].get(edits.fingerprint(text) or "") if mine else None
                if who:
                    agent_uncommitted += 1
                    ai += 1
                    agents[who] = agents.get(who, 0) + 1
                continue
            authors[c["author"]] = authors.get(c["author"], 0) + 1
            if c["ai"]:
                ai += 1
                agents[c["agent"]] = agents.get(c["agent"], 0) + 1
            if c["time"] and (last is None or c["time"] > last):
                last = c["time"]
        f.update(
            ai_lines=ai,
            ai_fraction=round(ai / len(own), 4) if own else 0.0,
            agents=dict(sorted(agents.items(), key=lambda kv: -kv[1])),
            authors=[{"name": k, "lines": v} for k, v in sorted(authors.items(), key=lambda kv: -kv[1])[:5]],
            last_time=last,
            uncommitted_lines=uncommitted,
            agent_uncommitted_lines=agent_uncommitted,
            blame=_runs(f["start"], f["end"], line_sha),
        )
    return graph
