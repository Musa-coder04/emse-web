"""Feature layout, tier mapping and checkpoint masking.

Shared by training (ml/train_subject.py) and serving (predictor.py) so the
two can never disagree about column order or what "checkpoint k" means.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MAX_SLOTS = 5
MIN_TRAIN_SLOTS = 2   # a training record needs CM1 and CM2; a prediction needs only CM1
CM_COLS = [f"CM{i}" for i in range(1, MAX_SLOTS + 1)]
BEHAVIOURAL_COLS = ["absences", "study_time", "past_failures", "activities"]
TARGET_COL = "final_mark"

# predTier codes in schema.sql (same as the model's class index).
TIER_LABELS = {0: "At Risk", 1: "Monitor", 2: "On Track"}
N_CLASSES = len(TIER_LABELS)


def mark_to_tier(mark: float) -> int:
    """Final mark (0-20) -> tier code. 0-9 At Risk, 10-14 Monitor, 15-20 On Track
    (Omaddiyor & Lee, 2025). Fractional marks: < 10 is At Risk, < 15 is Monitor."""
    if mark is None or (isinstance(mark, float) and np.isnan(mark)):
        raise ValueError("final mark is missing")
    if not 0 <= mark <= 20:
        raise ValueError(f"final mark {mark} is outside 0-20")
    if mark < 10:
        return 0
    if mark < 15:
        return 1
    return 2


def feature_names(cm_slots: int) -> list[str]:
    """Model input columns for a model trained on CM1..CM<cm_slots>."""
    return CM_COLS[:cm_slots] + BEHAVIOURAL_COLS


def mask_to_checkpoint(X: pd.DataFrame, k: int) -> pd.DataFrame:
    """Cumulative-cutoff masking: at checkpoint k only CM1..CMk are known,
    so every CM slot after k becomes NaN. Behavioural columns are untouched."""
    out = X.copy()
    for col in CM_COLS[k:]:
        if col in out.columns:
            out[col] = np.nan
    return out
