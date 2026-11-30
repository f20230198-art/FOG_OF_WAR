"""How hard a function is to understand, and so how many checks clear its fog.

The score is computed from the function's own code at scan time, with no LLM:

  decision points  2 each   if/elif, loops, try/except handlers, and/or, comprehensions,
                            conditional expressions, match cases
  callees          1 each   distinct functions in the repo it calls
  length           1 per 10 own lines of code
  nesting          1 per level of block nesting beyond the first
  concepts         1 each   concepts tagged beyond the first two
  risky            +4       auth, secrets, SQL, crypto ... (concepts marked risky)

Decision points weigh most: 30 lines of plain setup are easier to follow than
8 lines with three branches. The score maps to a tier, and the tier sets how
many correct checks clear the tile (see TIERS).
"""

from __future__ import annotations

import ast
import textwrap

from . import concepts as concepts_mod

# name, lowest score, checks needed to clear, distinct question kinds required, wrong answers allowed
TIERS = [
    {"tier": "trivial", "label": "Trivial", "min": 0, "checks": 1, "kinds": 1, "slips": 0},
    {"tier": "simple", "label": "Simple", "min": 3, "checks": 2, "kinds": 1, "slips": 0},
    {"tier": "moderate", "label": "Moderate", "min": 6, "checks": 3, "kinds": 2, "slips": 0},
    {"tier": "complex", "label": "Complex", "min": 12, "checks": 4, "kinds": 2, "slips": 1},
]
DEFAULT_TIER = TIERS[1]  # graphs scanned before difficulty existed keep today's two checks

_BLOCKS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith)
_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _parse(source: str) -> ast.AST | None:
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return None
    return next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))), None)


def _walk_own(node: ast.AST):
    """Nodes in the function's own body, not inside nested functions, classes or lambdas."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _NESTED_SCOPES):
            continue
        yield child
        yield from _walk_own(child)


def _decisions(fn_node: ast.AST) -> int:
    n = 0
    for node in _walk_own(fn_node):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp)):
            n += 1
        elif isinstance(node, ast.ExceptHandler):
            n += 1
        elif isinstance(node, ast.BoolOp):
            n += len(node.values) - 1
        elif isinstance(node, ast.comprehension):
            n += 1 + len(node.ifs)
        elif isinstance(node, ast.match_case):
            n += 1
    return n


def _nesting(node: ast.AST, depth: int = 0) -> int:
    deepest = depth
    elif_node = (node.orelse[0] if isinstance(node, ast.If) and len(node.orelse) == 1
                 and isinstance(node.orelse[0], ast.If) else None)
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _NESTED_SCOPES):
            continue
        # an `elif` is the same level as its `if`, not a block inside it
        d = depth + 1 if isinstance(child, _BLOCKS) and child is not elif_node else depth
        deepest = max(deepest, _nesting(child, d))
    return deepest


def score(fn: dict) -> dict:
    """The difficulty record stored on each function in graph.json."""
    node = _parse(fn.get("source", ""))
    decisions = _decisions(node) if node else 0
    nesting = max(0, _nesting(node) - 1) if node else 0
    callees = len([c for c in fn.get("calls", []) if c != fn.get("id")])
    lines = len(fn.get("own_lines") or []) or max(0, fn.get("end", 0) - fn.get("start", 0) + 1)
    concept_ids = {c["id"] for c in fn.get("concepts", [])}
    risky = sorted(c for c in concept_ids if (concepts_mod.BY_ID.get(c) and concepts_mod.BY_ID[c].risky))
    parts = {
        "decisions": 2 * decisions,
        "callees": callees,
        "length": lines // 10,
        "nesting": nesting,
        "concepts": max(0, len(concept_ids) - 2),
        "risky": 4 if risky else 0,
    }
    total = sum(parts.values())
    t = tier_for(total, bool(risky))
    return {"score": total, "tier": t["tier"], "parts": parts, "risky": risky,
            "facts": {"decision_points": decisions, "callees": callees, "lines": lines, "nesting": nesting}}


def tier_for(total: int, risky: bool = False) -> dict:
    if risky:
        return TIERS[-1]
    return [t for t in TIERS if total >= t["min"]][-1]


def tier_of(fn: dict) -> dict:
    """The tier settings for a function; DEFAULT_TIER for graphs scanned before difficulty existed."""
    name = (fn.get("difficulty") or {}).get("tier")
    return next((t for t in TIERS if t["tier"] == name), DEFAULT_TIER)


def annotate(graph: dict) -> None:
    for fn in graph.get("functions", []):
        fn["difficulty"] = score(fn)
