"""Understanding Receipt: did the people on a PR understand the AI code in it?

Understanding is measured on each developer's own machine (their checks and
their learner model), so the receipt is built locally and each person posts
their own part. One PR comment holds everyone's: each person's numbers are
kept in the comment as data, and the comment is re-rendered from all of them,
so the author and a reviewer can each run `fog receipt --post` and end up in
the same receipt.

For each person: of the AI-written functions this PR changes, how much they
cleared with a check, how much they only marked as understood (no check), and
which risky ones (auth, secrets, SQL, crypto) are still fogged.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import concepts, store
from .graph import FOG_THRESHOLD, build_graph, is_understood
from .scanner import file_sha1

MARKER = "<!-- fog-of-war:receipt -->"
DATA = re.compile(r"<!-- fog-of-war:person (\{.*?\}) -->")
MAX_LISTED = 12


class ReceiptError(Exception):
    pass


def _run(args: list[str], cwd: Path, input: str | None = None) -> str:
    try:
        p = subprocess.run(args, cwd=cwd, input=input, capture_output=True, text=True, encoding="utf-8")
    except FileNotFoundError as e:
        raise ReceiptError(f"{args[0]} is not installed") from e
    if p.returncode != 0:
        raise ReceiptError(f"`{' '.join(args[:3])}` failed: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout


# ------------------------------------------------------------------ what the PR changes

def changed_lines(repo: Path, base: str) -> dict[str, set[int]]:
    """Line numbers (in HEAD) that the branch added or changed since it left `base`, per Python file."""
    mb = _run(["git", "merge-base", base, "HEAD"], repo).strip()
    diff = _run(["git", "diff", "-U0", "--no-color", "--no-ext-diff", mb, "HEAD", "--", "*.py"], repo)
    out: dict[str, set[int]] = {}
    cur: str | None = None
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else None
            if cur is not None:
                out.setdefault(cur, set())
        elif line.startswith("@@") and cur is not None:
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if m:
                start, n = int(m.group(1)), int(m.group(2) or 1)
                out[cur].update(range(start, start + n) if n else [max(start, 1)])  # n=0: lines deleted here
    return {f: ls for f, ls in out.items() if ls}


def fresh_graph(repo: Path, files: list[str]) -> dict:
    """The map, rebuilt if any changed file differs from what it was built from."""
    g = store.read_json(store.graph_path(repo))
    if g is not None:
        sha = {m["file"]: m.get("sha1") for m in g["modules"]}
        if all(sha.get(f) == file_sha1(repo / f) for f in files if (repo / f).is_file()):
            return g
    g = build_graph(repo)
    store.write_json(store.graph_path(repo), g)
    return g


# ------------------------------------------------------------------ one person's part

def person_facts(graph: dict, changed: dict[str, set[int]], understood: dict) -> dict:
    touched = [f for f in graph["functions"]
               if f["file"] in changed and changed[f["file"]] & set(range(f["start"], f["end"] + 1))]
    ai = [f for f in touched if f.get("ai_fraction", 0.0) > FOG_THRESHOLD]
    total = sum(f.get("total_lines", 0) for f in ai)
    checked = manual = 0
    checked_lines = 0
    fogged = []
    for f in ai:
        if is_understood(f, understood):
            if understood[f["id"]].get("via") == "check":
                checked += 1
                checked_lines += f.get("total_lines", 0)
            else:
                manual += 1
        else:
            risky = sorted({concepts.BY_ID[t["id"]].label for t in f.get("concepts", [])
                            if t["id"] in concepts.BY_ID and concepts.BY_ID[t["id"]].risky})
            fogged.append({"id": f["id"], "file": f["file"], "line": f["lineno"], "name": f["qualname"],
                           "lines": f.get("total_lines", 0), "risky": risky})
    fogged.sort(key=lambda x: (not x["risky"], -x["lines"]))
    return {"functions": len(touched), "ai_functions": len(ai), "ai_lines": total,
            "checked": checked, "checked_lines": checked_lines, "manual": manual,
            "fogged": len(fogged), "risky_fogged": sum(1 for x in fogged if x["risky"]),
            "fogged_list": fogged[:MAX_LISTED]}


# ------------------------------------------------------------------ the comment

def _pct(a: int, b: int) -> str:
    return f"{round(100 * a / b)}%" if b else "n/a"


def _data_comment(p: dict) -> str:
    # an HTML comment cannot contain "--"; - keeps the JSON valid
    return "<!-- fog-of-war:person " + json.dumps(p, separators=(",", ":")).replace("--", "-\\u002d") + " -->"


def parse(body: str) -> dict[str, dict]:
    out = {}
    for m in DATA.finditer(body or ""):
        try:
            p = json.loads(m.group(1))
            out[p["login"]] = p
        except (json.JSONDecodeError, KeyError):
            continue
    return out


def render(people: dict[str, dict], pr: dict) -> str:
    rows = sorted(people.values(), key=lambda p: (p["role"] != "author", p["at"]))
    first = rows[0]
    lines = [MARKER, "### Understanding Receipt", ""]
    lines.append(f"This PR changes {first['functions']} Python function{'s' if first['functions'] != 1 else ''}; "
                 f"{first['ai_functions']} of them are more than {round(FOG_THRESHOLD * 100)}% AI-written "
                 f"({first['ai_lines']} lines). "
                 "Each person below answered questions about that code, taken from a real recorded run of it, "
                 "on their own machine.")
    lines.append("")
    lines.append("| | Cleared with a check | Marked understood, no check | Still fogged | Risky and fogged |")
    lines.append("|---|---|---|---|---|")
    for p in rows:
        lines.append(f"| @{p['login']} ({p['role']}) | {_pct(p['checked_lines'], p['ai_lines'])} "
                     f"({p['checked']} of {p['ai_functions']} functions) | {p['manual']} | {p['fogged']} | "
                     f"{'**' + str(p['risky_fogged']) + '**' if p['risky_fogged'] else '0'} |")
    lines.append("")
    for p in rows:
        if not p["fogged_list"]:
            continue
        lines.append(f"<details><summary>Still fogged for @{p['login']}</summary>")
        lines.append("")
        for x in p["fogged_list"]:
            risk = f": risky ({', '.join(x['risky'])})" if x["risky"] else ""
            lines.append(f"- `{x['name']}` in `{x['file']}` line {x['line']}, {x['lines']} lines{risk}")
        more = p["fogged"] - len(p["fogged_list"])
        if more > 0:
            lines.append(f"- and {more} more")
        lines.append("")
        lines.append("</details>")
        lines.append("")
    stamps = ", ".join(f"@{p['login']} at `{p['sha'][:7]}` on {time.strftime('%Y-%m-%d', time.gmtime(p['at']))}"
                       for p in rows)
    lines.append(f"<sub>Fog of War. Each row was posted by that person with `fog receipt --post` ({stamps}). "
                 "\"Marked understood, no check\" means they lifted the fog by hand.</sub>")
    lines.extend(_data_comment(p) for p in rows)
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ GitHub via gh

def pr_view(repo: Path, number: int | None) -> dict:
    args = ["gh", "pr", "view"] + ([str(number)] if number else []) + [
        "--json", "number,url,author,baseRefName,headRefOid,headRefName"]
    return json.loads(_run(args, repo))


def me(repo: Path) -> str:
    return _run(["gh", "api", "user", "--jq", ".login"], repo).strip()


def find_comment(repo: Path, number: int) -> dict | None:
    out = _run(["gh", "api", "--paginate", f"repos/{{owner}}/{{repo}}/issues/{number}/comments",
                "--jq", ".[] | {id, body} | @json"], repo)
    for line in out.splitlines():
        c = json.loads(json.loads(line)) if line.startswith('"') else json.loads(line)
        if MARKER in (c.get("body") or ""):
            return c
    return None


def build(repo: Path, *, pr: int | None = None, base: str | None = None, login: str | None = None,
          use_gh: bool = True) -> dict:
    """Everything for this person's part of the receipt, without posting anything."""
    info = pr_view(repo, pr) if use_gh else {}
    base_ref = base or (f"origin/{info['baseRefName']}" if info.get("baseRefName") else "main")
    try:
        _run(["git", "rev-parse", "--verify", "-q", base_ref], repo)
    except ReceiptError:
        base_ref = info.get("baseRefName") or base_ref  # no remote-tracking branch: try the local one
    changed = changed_lines(repo, base_ref)
    g = fresh_graph(repo, list(changed))
    facts = person_facts(g, changed, store.load_state(repo)["understood"])
    head = _run(["git", "rev-parse", "HEAD"], repo).strip()
    author = (info.get("author") or {}).get("login")
    who = login or (me(repo) if use_gh else "you")
    warn = []
    if info.get("headRefOid") and info["headRefOid"] != head:
        warn.append(f"your checkout is at {head[:7]} but the PR head is {info['headRefOid'][:7]}; "
                    "the receipt describes your checkout")
    return {"pr": info, "base": base_ref, "changed_files": sorted(changed), "warnings": warn,
            "person": {"login": who, "role": "author" if who == author else "reviewer",
                       "sha": head, "at": int(time.time()), **facts}}


def post(repo: Path, built: dict) -> str:
    """Create or update the receipt comment with this person's part. Returns the comment URL or id."""
    number = built["pr"]["number"]
    existing = find_comment(repo, number)
    people = parse(existing["body"]) if existing else {}
    people[built["person"]["login"]] = built["person"]
    body = render(people, built["pr"])
    payload = json.dumps({"body": body})  # JSON on stdin: the body is sent exactly, never type-guessed
    if existing:
        out = _run(["gh", "api", "-X", "PATCH", f"repos/{{owner}}/{{repo}}/issues/comments/{existing['id']}",
                    "--input", "-", "--jq", ".html_url"], repo, input=payload)
    else:
        out = _run(["gh", "api", "-X", "POST", f"repos/{{owner}}/{{repo}}/issues/{number}/comments",
                    "--input", "-", "--jq", ".html_url"], repo, input=payload)
    return out.strip()
