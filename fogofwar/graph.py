"""Build the map (scan + authorship) and compute fog and comprehension debt."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from . import difficulty, tagger
from .authorship import annotate
from .scanner import scan

FOG_THRESHOLD = 0.3  # PRD: tiles with ai_fraction > 0.3 that are not understood are under fog


def build_graph(root: Path) -> dict:
    g = scan(root)
    annotate(root, g)
    tagger.annotate(root, g)
    difficulty.annotate(g)  # after tagging: risky concepts raise the tier
    g["version"] = 1
    g["scanned_at"] = int(time.time())
    g["fog_threshold"] = FOG_THRESHOLD
    return g


def source_hash(fn: dict) -> str:
    return hashlib.sha1(fn["source"].encode("utf-8")).hexdigest()[:16]


def is_understood(fn: dict, understood: dict) -> bool:
    """Understanding is tied to the exact code: if the function changed since it
    was cleared, the clearance no longer counts."""
    mark = understood.get(fn["id"])
    return bool(mark) and mark.get("source_hash") == source_hash(fn)


def is_fogged(fn: dict, understood: dict) -> bool:
    return fn.get("ai_fraction", 0.0) > FOG_THRESHOLD and not is_understood(fn, understood)


def debt_stats(graph: dict, understood: dict) -> dict:
    """Comprehension debt = share of function code lines that sit under fog."""
    total = fog = ai = 0
    tiles = fogged = ai_tiles = cleared = 0
    for f in graph["functions"]:
        n = f.get("total_lines", 0)
        total += n
        ai += f.get("ai_lines", 0)
        tiles += 1
        if f.get("ai_fraction", 0.0) > FOG_THRESHOLD:
            ai_tiles += 1
            if is_fogged(f, understood):
                fogged += 1
                fog += n
            else:
                cleared += 1
    return {
        "total_lines": total,
        "ai_lines": ai,
        "fog_lines": fog,
        "debt": round(fog / total, 4) if total else 0.0,
        "tiles": tiles,
        "ai_tiles": ai_tiles,
        "fogged_tiles": fogged,
        "cleared_tiles": cleared,
    }
