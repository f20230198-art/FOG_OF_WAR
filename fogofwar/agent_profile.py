"""Comprehension-aware agent: tell Claude Code how to write code I can follow.

Renders a short block for CLAUDE.md from the learner model: concepts this repo
uses that I am still learning (explain them inline), the weakest ones (leave a
small TODO(human) so I write that piece myself), what I already know (skip
it), and where the fog is. The block sits between two markers; nothing outside
them is ever changed. Once written, it is refreshed after every graded answer,
so the instructions follow what I actually know.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from . import concepts, learner
from .graph import debt_stats, is_fogged

START = "<!-- fog-of-war:profile:start -->"
END = "<!-- fog-of-war:profile:end -->"
FILENAME = "CLAUDE.md"
MAX_LEARNING = 8
MAX_TODO = 2

LEVEL = {"student": "a student", "junior": "a junior developer", "mid": "a mid-level developer",
         "senior": "a senior developer"}
STYLE = {
    "code-first": "Lead with the code; keep prose short.",
    "analogy-first": "Open a tricky idea with a one-line everyday analogy, then tie it to the exact code.",
    "visual-first": "Describe how data and control move through the functions, step by step.",
}


def _usage(graph: dict) -> dict[str, int]:
    n: dict[str, int] = {}
    for f in graph["functions"]:
        for cid in {t["id"] for t in f.get("concepts", [])}:
            n[cid] = n.get(cid, 0) + 1
    return n


def build(graph: dict, understood: dict) -> dict | None:
    """The facts the block is written from, or None before onboarding."""
    profile = learner.load_profile()
    if not profile:
        return None
    mastery = learner.load_mastery()
    used = _usage(graph)
    rows = []
    for cid, n in used.items():
        c = concepts.BY_ID.get(cid)
        if not c:
            continue
        m = mastery["concepts"].get(cid, {})
        rows.append({"id": cid, "label": c.label, "risky": c.risky, "functions": n,
                     "p": round(learner.p_known(cid, profile, mastery), 2), "answers": m.get("n", 0)})
    learning = sorted((r for r in rows if r["p"] < learner.THRESHOLD), key=lambda r: (r["p"], -r["functions"]))
    known = sorted((r for r in rows if r["p"] >= learner.THRESHOLD), key=lambda r: -r["functions"])
    # TODO(human) goes to the weakest concepts that show up in more than one place here
    todo = [r for r in learning if r["functions"] >= 2][:MAX_TODO]

    fog_files: dict[str, int] = {}
    for f in graph["functions"]:
        if is_fogged(f, understood):
            fog_files[f["file"]] = fog_files.get(f["file"], 0) + f.get("total_lines", 0)
    return {
        "profile": profile, "learning": learning[:MAX_LEARNING], "more_learning": max(0, len(learning) - MAX_LEARNING),
        "todo": todo, "known": known, "stats": debt_stats(graph, understood),
        "fog_files": sorted(fog_files, key=lambda k: -fog_files[k])[:5],
        "answers": sum(m.get("n", 0) for m in mastery["concepts"].values()),
    }


def render(facts: dict) -> str:
    p = facts["profile"]
    s = facts["stats"]
    out = [START, "## Writing code I can follow (Fog of War)", ""]
    n = facts["answers"]
    source = (f"my answers to questions about this repo's recorded runs ({n} so far)" if n
              else "what I said I know when I set up; no answers yet")
    out.append(f"I am {LEVEL.get(p.get('experience'), 'a developer')}. These notes come from {source}, scored with "
               f"Bayesian Knowledge Tracing: each number is the chance I know a concept, and {learner.THRESHOLD} "
               f"counts as understood. Fog of War rewrites this block as I learn; edit outside it, not inside.")
    out.append("")
    if facts["learning"]:
        out.append("**Still learning: explain these where you use them.** When code you write or change uses one of "
                   "these, add a short comment at that spot saying what it does and why it is needed here, and "
                   "mention it in your reply.")
        for r in facts["learning"]:
            risky = ", security-sensitive" if r["risky"] else ""
            out.append(f"- {r['label']} ({r['p']:.2f}; used in {r['functions']} function{'s' if r['functions'] != 1 else ''} here{risky})")
        if facts["more_learning"]:
            out.append(f"- and {facts['more_learning']} more below {learner.THRESHOLD}")
        out.append("")
    if facts["todo"]:
        names = " or ".join(r["label"] for r in facts["todo"])
        out.append(f"**Leave one small piece for me.** When a task needs a short, self-contained piece of logic "
                   f"(under about 10 lines) that uses {names}, write everything around it and leave the piece to me "
                   f"as a stub that fails loudly:")
        out.append("")
        out.append("```python")
        out.append("# TODO(human): <what it must do, its inputs and output, one edge case to handle>")
        out.append("raise NotImplementedError")
        out.append("```")
        out.append("")
        out.append("Then tell me where it is and give one hint. At most one per task, and skip it for urgent fixes.")
        out.append("")
    if facts["known"]:
        out.append("**Already understood: no need to explain.** "
                   + ", ".join(r["label"] for r in facts["known"][:12]) + ".")
        out.append("")
    if s["fogged_tiles"]:
        files = ", ".join(f"`{f}`" for f in facts["fog_files"])
        out.append(f"**Fog.** {s['fogged_tiles']} of {s['tiles']} functions here are AI-written and I have not yet "
                   f"shown I understand them (comprehension debt {s['debt'] * 100:.0f}%). Most of it is in {files}. "
                   f"When you change those files, keep each diff small and say in plain words what changed and why.")
        out.append("")
    style = STYLE.get(p.get("style", ""), "")
    depth = "Keep explanations to the gist." if p.get("depth") == "gist" else ""
    if style or depth:
        out.append(f"**Style.** {' '.join(x for x in (style, depth) if x)}")
        out.append("")
    out.append(f"_Updated {time.strftime('%Y-%m-%d %H:%M')} by `fog profile`._")
    out.append(END)
    return "\n".join(out)


_BLOCK = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)


def path(repo: Path) -> Path:
    return repo / FILENAME


def present(repo: Path) -> bool:
    p = path(repo)
    return p.is_file() and START in p.read_text(encoding="utf-8")


def write(repo: Path, block: str) -> Path:
    """Insert or replace the block; the rest of CLAUDE.md is left exactly as it was."""
    p = path(repo)
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    if START in text:
        new = _BLOCK.sub(lambda _: block, text, count=1)
    else:
        new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
    if new != text:
        p.write_text(new, encoding="utf-8", newline="\n")
    return p


def remove(repo: Path) -> bool:
    p = path(repo)
    if not present(repo):
        return False
    text = p.read_text(encoding="utf-8")
    new = re.sub(r"\n*" + _BLOCK.pattern + r"\n?", "\n", text, count=1, flags=re.S).strip("\n")
    if new:
        p.write_text(new + "\n", encoding="utf-8", newline="\n")
    else:
        p.unlink()  # the file held nothing but our block, so it was ours
    return True


def refresh(repo: Path, graph: dict, understood: dict) -> bool:
    """Rewrite the block if the developer already opted in by writing it once."""
    if not present(repo):
        return False
    facts = build(graph, understood)
    if facts is None:
        return False
    block = render(facts)
    m = _BLOCK.search(path(repo).read_text(encoding="utf-8"))
    if m and _undated(m.group(0)) == _undated(block):
        return False  # only the timestamp would change: leave the file alone
    write(repo, block)
    return True


def _undated(block: str) -> str:
    return re.sub(r"^_Updated .*$", "", block, flags=re.M)
