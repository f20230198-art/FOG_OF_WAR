"""Test A (PRD section 11): does the learner model work?

Fits Bayesian Knowledge Tracing (pyBKT) on the public ASSISTments 2009
skill-builder data used in pyBKT's own examples, holds out 20% of students,
and reports next-answer AUC on them against a baseline that predicts each
skill's average correctness from the training students.

Usage:  python scripts/test_a_assistments.py [--skills N]
Writes: results/test_a.json (the numbers quoted in the README and the pitch)
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from pyBKT.models import Model

URL = "https://raw.githubusercontent.com/CAHLR/pyBKT-examples/master/data/as.csv"
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "as.csv"
OUT = ROOT / "results" / "test_a.json"


def auc(y: np.ndarray, p: np.ndarray) -> float:
    """Rank-based AUC (Mann-Whitney U), no sklearn needed."""
    order = np.argsort(p, kind="mergesort")
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    # average ranks for ties
    _, inv, counts = np.unique(p, return_inverse=True, return_counts=True)
    sums = np.bincount(inv, weights=ranks)
    ranks = (sums / counts)[inv]
    pos = y == 1
    n_pos, n_neg = pos.sum(), (~pos).sum()
    return float((ranks[pos].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skills", type=int, default=20, help="most-practised skills to fit (all fits are per skill)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--fits", type=int, default=3, help="random restarts per skill")
    args = ap.parse_args()

    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading {URL}")
        urllib.request.urlretrieve(URL, CACHE)
    df = pd.read_csv(CACHE, encoding="latin-1", low_memory=False)
    df = df.dropna(subset=["skill_name"])
    df = df[df["correct"].isin([0, 1])]
    top = df["skill_name"].value_counts().head(args.skills).index.tolist()
    df = df[df["skill_name"].isin(top)].sort_values("order_id")

    rng = np.random.default_rng(args.seed)
    students = df["user_id"].unique()
    test_students = set(rng.choice(students, size=len(students) // 5, replace=False))
    train = df[~df["user_id"].isin(test_students)]
    test = df[df["user_id"].isin(test_students)]

    t0 = time.time()
    model = Model(seed=args.seed, num_fits=args.fits, parallel=False)
    model.fit(data=train, skills=top)
    fit_s = time.time() - t0

    pred = model.predict(data=test)
    skill_mean = train.groupby("skill_name")["correct"].mean()
    # score BKT and the baseline on exactly the same rows (pyBKT drops some; drop NaN predictions too)
    pred = pred.assign(base=pred["skill_name"].map(skill_mean))
    # stronger baseline (PRD Test B's "use their average"): the student's own running average
    # on that skill before this answer; first attempt falls back to the skill average
    pred = pred.sort_values("order_id")
    g = pred.groupby(["user_id", "skill_name"])["correct"]
    prev_mean = (g.cumsum() - pred["correct"]) / g.cumcount().replace(0, np.nan)
    pred = pred.assign(student_avg=prev_mean.fillna(pred["base"]))
    usable = pred.dropna(subset=["correct_predictions", "base"])
    p_student = usable["student_avg"].to_numpy()
    y = usable["correct"].to_numpy().astype(int)
    p_bkt = usable["correct_predictions"].to_numpy()
    p_base = usable["base"].to_numpy()

    params = model.params().reset_index()
    result = {
        "dataset": "ASSISTments 2009 skill builder (pyBKT examples as.csv)",
        "source": URL,
        "skills": len(top),
        "students": {"train": int(len(students) - len(test_students)), "test": int(len(test_students))},
        "rows": {"train": int(len(train)), "test": int(len(test)), "scored": int(len(usable)),
                 "not_scored": int(len(test) - len(usable))},
        "auc": {"bkt": round(auc(y, p_bkt), 4),
                "student_running_average_baseline": round(auc(y, p_student), 4),
                "skill_average_baseline": round(auc(y, p_base), 4)},
        "rmse": {"bkt": round(float(np.sqrt(np.mean((y - p_bkt) ** 2))), 4),
                 "student_running_average_baseline": round(float(np.sqrt(np.mean((y - p_student) ** 2))), 4),
                 "skill_average_baseline": round(float(np.sqrt(np.mean((y - p_base) ** 2))), 4)},
        "fit_seconds": round(fit_s, 1),
        "seed": args.seed,
        "median_params": {k: round(float(params[params["param"] == k]["value"].median()), 3)
                          for k in ("prior", "learns", "guesses", "slips")},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
