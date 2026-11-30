"""Learner model: Bayesian Knowledge Tracing per concept, per developer.

Each concept has P(known). Onboarding sets the prior; every answer about a
function updates every concept that function uses:

    correct: P(L|c) = P(L)(1-S) / (P(L)(1-S) + (1-P(L))G)
    wrong:   P(L|w) = P(L)S     / (P(L)S     + (1-P(L))(1-G))
    then     P(L)   = P(L|obs) + (1 - P(L|obs)) T

G (guess) is 1/number-of-options for multiple choice; S (slip) and T (learn)
start from defaults and are re-fitted with pyBKT once a concept has enough
answers. A tile clears when its questions are right and every concept it uses
is above THRESHOLD (PRD section 11).

Profile and mastery live in ~/.fogofwar (override with FOG_HOME), because what
you know carries across projects.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from . import concepts, store

THRESHOLD = 0.7
DEFAULT_SLIP = 0.1
DEFAULT_LEARN = 0.15
EXPERIENCE_PRIOR = {"student": 0.15, "junior": 0.3, "mid": 0.45, "senior": 0.6}
STRONG, WEAK, NEW = 0.85, 0.3, 0.1
MIN_ROWS_TO_FIT = 20


def home() -> Path:
    return Path(os.environ.get("FOG_HOME") or Path.home() / ".fogofwar")


def _p(name: str) -> Path:
    return home() / name


def load_profile() -> dict | None:
    return store.read_json(_p("profile.json"))


def save_profile(profile: dict) -> None:
    store.write_json(_p("profile.json"), profile)


def load_mastery() -> dict:
    m = store.read_json(_p("mastery.json")) or {}
    m.setdefault("concepts", {})
    return m


def load_params() -> dict:
    return store.read_json(_p("bkt_params.json")) or {}


def prior(cid: str, profile: dict | None) -> float:
    if not profile:
        return EXPERIENCE_PRIOR["mid"] / 1.5  # no onboarding yet: an honest "don't know"
    if cid in profile.get("strong", []):
        return STRONG
    if cid in profile.get("new", []):
        return NEW
    if cid in profile.get("weak", []):
        return WEAK
    return EXPERIENCE_PRIOR.get(profile.get("experience", "mid"), 0.45)


def p_known(cid: str, profile: dict | None = None, mastery: dict | None = None) -> float:
    profile = load_profile() if profile is None else profile
    mastery = load_mastery() if mastery is None else mastery
    row = mastery["concepts"].get(cid)
    return row["p"] if row else prior(cid, profile)


def _params(cid: str, n_options: int, params: dict) -> tuple[float, float, float]:
    fitted = params.get(cid) or params.get("_all") or {}
    guess = 1.0 / max(2, n_options)
    return guess, float(fitted.get("slips", DEFAULT_SLIP)), float(fitted.get("learns", DEFAULT_LEARN))


def bkt_step(p: float, correct: bool, guess: float, slip: float, learn: float) -> float:
    if correct:
        post = p * (1 - slip) / (p * (1 - slip) + (1 - p) * guess)
    else:
        post = p * slip / (p * slip + (1 - p) * (1 - guess))
    return post + (1 - post) * learn


def projection(cids: list[str], n_options: int) -> list[dict]:
    """Where each concept stands now, and after a right or wrong answer."""
    profile, mastery, params = load_profile(), load_mastery(), load_params()
    out = []
    for cid in cids:
        p = p_known(cid, profile, mastery)
        g, s, t = _params(cid, n_options, params)
        c = concepts.BY_ID.get(cid)
        out.append({"id": cid, "label": c.label if c else cid, "risky": bool(c and c.risky), "p": round(p, 3),
                    "if_correct": round(bkt_step(p, True, g, s, t), 3),
                    "if_wrong": round(bkt_step(p, False, g, s, t), 3),
                    "answers": mastery["concepts"].get(cid, {}).get("n", 0)})
    return out


def observe(cids: list[str], correct: bool, n_options: int, *, source: str, fn: str | None = None) -> list[dict]:
    """Apply one graded answer to every concept it touches; returns before/after."""
    profile, mastery, params = load_profile(), load_mastery(), load_params()
    changes = []
    now = int(time.time())
    for cid in dict.fromkeys(cids):
        before = p_known(cid, profile, mastery)
        g, s, t = _params(cid, n_options, params)
        after = bkt_step(before, correct, g, s, t)
        row = mastery["concepts"].setdefault(cid, {"n": 0, "correct": 0})
        row.update(p=round(after, 4), n=row["n"] + 1, correct=row["correct"] + int(correct), updated=now)
        changes.append({"id": cid, "before": round(before, 3), "after": round(after, 3)})
    store.write_json(_p("mastery.json"), mastery)
    store.append_jsonl(_p("answers.jsonl"), {"t": now, "concepts": list(dict.fromkeys(cids)), "correct": correct,
                                             "options": n_options, "source": source, "fn": fn})
    return changes


def below_threshold(cids: list[str]) -> list[dict]:
    return [c for c in projection(cids, 4) if c["p"] < THRESHOLD]


def fit() -> dict:
    """Re-fit slip/learn per concept with pyBKT from this developer's answer log."""
    import pandas as pd
    from pyBKT.models import Model

    rows = []
    path = _p("answers.jsonl")
    if path.exists():
        import json
        for k, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            r = json.loads(line)
            for cid in r["concepts"]:
                rows.append({"order_id": k, "user_id": "me", "skill_name": cid, "correct": int(r["correct"])})
    df = pd.DataFrame(rows)
    if df.empty:
        return {"fitted": [], "reason": "no answers yet"}
    counts = df["skill_name"].value_counts()
    skills = [s for s, n in counts.items() if n >= MIN_ROWS_TO_FIT]
    params: dict = {}
    if skills:
        model = Model(seed=42, num_fits=3, parallel=False)
        model.fit(data=df[df["skill_name"].isin(skills)], skills=skills)
        for _, r in model.params().reset_index().iterrows():
            if r["param"] in ("slips", "learns", "guesses", "prior"):
                params.setdefault(r["skill"], {})[r["param"]] = round(float(r["value"]), 4)
    if len(df) >= MIN_ROWS_TO_FIT:
        model = Model(seed=42, num_fits=3, parallel=False)
        model.fit(data=df.assign(skill_name="_all"), skills=["_all"])
        for _, r in model.params().reset_index().iterrows():
            if r["param"] in ("slips", "learns", "guesses", "prior"):
                params.setdefault("_all", {})[r["param"]] = round(float(r["value"]), 4)
    store.write_json(_p("bkt_params.json"), params)
    return {"fitted": sorted(params), "rows": int(len(df))}
