"""Hyperparameter search for one subject (pure: no database, no web).

Same split as training (ml.train_subject.make_split). Each candidate setting is
scored by 5-fold stratified CV on the TRAINING part only, with masking applied
to every training fold. Objective: macro F1 averaged over checkpoints (one model
serves every checkpoint). XGBoost and Random Forest are searched independently;
each winner is refit on the whole training part and scored on the test part.
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold

from app.ml_models.features import TIER_LABELS
from ml.params import DEFAULT_TEST_SIZE, LABELS, MODEL_NAMES, SUGGESTIONS, split_text
from ml.train_subject import build_meta, evaluate, fit_masked, make_split, note_skipped

MIN_PER_TIER_TUNE = 5
FOLDS = 5
CANDIDATE_SEED = 123


@dataclass
class SearchResult:
    settings: dict
    xgb: object
    rf: object | None
    meta: dict
    metrics: dict
    cv_scores: dict = field(default_factory=dict)
    seconds_per_candidate: float = 0.0


def tune_allowed(df: pd.DataFrame, num_slots: int, coursework_only: bool,
                 test_size: float = DEFAULT_TEST_SIZE) -> tuple[bool, str | None]:
    """Whether a 5-fold search is possible on this data, with a plain reason if not."""
    try:
        split = make_split(df, num_slots, test_size=test_size)
    except ValueError as err:
        return False, f"Not enough data to train: {err}"
    counts = split.y_tr.value_counts().reindex(list(TIER_LABELS), fill_value=0)
    short = [TIER_LABELS[t] for t, n in counts.items() if n < MIN_PER_TIER_TUNE]
    if short:
        return False, (f"Auto-tune needs at least {MIN_PER_TIER_TUNE} training students in every tier; "
                       f"too few in: {', '.join(short)}.")
    return True, None


def candidates(kind: str, start: dict, n: int, seed: int = CANDIDATE_SEED) -> list[dict]:
    """`start` first, then distinct random combinations of the suggested values."""
    space = SUGGESTIONS[kind]
    keys = list(space)
    grid = [dict(zip(keys, combo)) for combo in itertools.product(*(space[k] for k in keys))]
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(grid))
    key = lambda c: repr(sorted(c.items()))  # noqa: E731
    out, seen = [dict(start)], {key(start)}
    for i in order:
        if len(out) >= n:
            break
        c = grid[i]
        if key(c) not in seen:
            seen.add(key(c))
            out.append(c)
    return out


def describe(one_model: dict) -> str:
    """'class balancing on, learning rate 0.05, tree depth 4' for the process log."""
    def shown(v):
        return ("on" if v else "off") if isinstance(v, bool) else "no limit" if v is None else f"{v:g}"
    return ", ".join(f"{LABELS[k].lower()} {shown(v)}" for k, v in one_model.items())


def objective(per_checkpoint_f1: dict[int, float], k_max: int, exclude_last: bool) -> float:
    ks = [k for k in range(1, k_max + 1) if not (exclude_last and k == k_max)]
    return float(np.mean([per_checkpoint_f1[k] for k in ks]))


def _cv_score(kind, one_model, X_tr, y_tr, k_max, exclude_last, seed) -> float:
    skf = StratifiedKFold(FOLDS, shuffle=True, random_state=seed)
    scores = []
    for tr_i, va_i in skf.split(X_tr, y_tr):
        model = fit_masked(kind, one_model, X_tr.iloc[tr_i], y_tr.iloc[tr_i], k_max, seed)
        ev = evaluate(model, X_tr.iloc[va_i], y_tr.iloc[va_i], k_max)
        scores.append(objective({int(k): v["macro_f1"] for k, v in ev.items()}, k_max, exclude_last))
    return float(np.mean(scores))


def search(df: pd.DataFrame, num_slots: int, start: dict, n_per_model: int, coursework_only: bool,
           progress: Callable[[int, int], None] = lambda d, t: None, seed: int = 42,
           note: Callable[[str], None] = lambda text: None,
           test_size: float = DEFAULT_TEST_SIZE) -> SearchResult:
    split = make_split(df, num_slots, seed, test_size)
    k_max = split.k_max
    exclude_last = coursework_only and k_max == num_slots
    kinds = ["xgb"] if coursework_only else ["xgb", "rf"]
    pools = {kind: candidates(kind, start[kind], n_per_model) for kind in kinds}
    total, done = sum(len(p) for p in pools.values()), 0
    best, cv_scores = {}, {}
    note(f"Loaded {len(df)} past student records; {len(split.X_te)} are set aside for the final test (split {split_text(test_size)})")
    note_skipped(note, df, split)
    note(f"Each combination is trained and checked {FOLDS} times on different parts of the data")
    t0 = time.perf_counter()
    for kind in kinds:
        scores = []
        note(f"Trying {len(pools[kind])} {MODEL_NAMES[kind]} combinations, starting with the current values")
        for i, cand in enumerate(pools[kind], start=1):
            score = _cv_score(kind, cand, split.X_tr, split.y_tr, k_max, exclude_last, seed)
            best_yet = bool(scores) and score > max(scores)
            scores.append(score)
            note(f"{MODEL_NAMES[kind]} {i}/{len(pools[kind])}: {score:.1%} F1{' (best so far)' if best_yet else ''}"
                 f" with {describe(cand)}")
            done += 1
            progress(done, total)
        cv_scores[kind] = scores
        best[kind] = pools[kind][int(np.argmax(scores))]
        note(f"Best {MODEL_NAMES[kind]}: {max(scores):.1%} F1 with {describe(best[kind])}")
    sec_per = (time.perf_counter() - t0) / max(total, 1)

    note("Training the best combination on all training records, then testing it…")
    xgb = fit_masked("xgb", best["xgb"], split.X_tr, split.y_tr, k_max, seed)
    xgb_metrics = evaluate(xgb, split.X_te, split.y_te, k_max)
    if exclude_last:
        xgb_metrics.pop(str(k_max), None)
    rf, rf_metrics = None, {}
    if "rf" in best:
        rf = fit_masked("rf", best["rf"], split.X_tr, split.y_tr, k_max, seed)
        rf_metrics = evaluate(rf, split.X_te, split.y_te, k_max)
    meta = build_meta(split, num_slots, best, xgb, rf, seed, test_size)
    meta["search"] = {"n_per_model": n_per_model, "folds": FOLDS,
                      "objective": "mean macro F1 over checkpoints"
                                   + (" (last checkpoint excluded)" if exclude_last else "")}
    return SearchResult(best, xgb, rf, meta, {"xgboost": xgb_metrics, "random_forest": rf_metrics},
                        cv_scores, sec_per)
