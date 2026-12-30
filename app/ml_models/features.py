"""Feature columns, tiers and checkpoint masking, shared by training and prediction."""
from __future__ import annotations

import numpy as np
import pandas as pd

MAX_SLOTS = 5
MIN_TRAIN_SLOTS = 2   # Training needs at least CM1 and CM2
CM_COLS = [f"CM{i}" for i in range(1, MAX_SLOTS + 1)]
BEHAVIOURAL_COLS = ["absences", "study_time", "past_failures", "activities"]
TARGET_COL = "final_mark"

# Tier codes
TIER_LABELS = {0: "At Risk", 1: "Monitor", 2: "On Track"}
N_CLASSES = len(TIER_LABELS)


def mark_to_tier(mark: float) -> int:
    """Convert a 0-20 final mark to a tier code."""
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
    """Model input columns, in order."""
    return CM_COLS[:cm_slots] + BEHAVIOURAL_COLS


def mask_to_checkpoint(X: pd.DataFrame, k: int) -> pd.DataFrame:
    """Hide the carry marks after checkpoint k."""
    out = X.copy()
    for col in CM_COLS[k:]:
        if col in out.columns:
            out[col] = np.nan
    return out
