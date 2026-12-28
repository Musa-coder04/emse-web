"""Model settings: what an admin may tune, its ranges, defaults and validation.

Settings shape (one dict per model; "rf" is absent for coursework-only subjects):
    {"xgb": {"balanced": bool, "learning_rate": float, "max_depth": int, "min_child_weight": float},
     "rf":  {"balanced": bool, "min_samples_leaf": int, "max_depth": int | None}}
Everything not listed here is fixed (FIXED_XGB / FIXED_RF) and never tuned.
"""
from __future__ import annotations

import math

from sklearn.ensemble import RandomForestClassifier
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

from app.ml_models.features import N_CLASSES

Settings = dict

DEFAULT_SETTINGS: Settings = {
    "xgb": {"balanced": True, "learning_rate": 0.03, "max_depth": 2, "min_child_weight": 3.0},
    "rf": {"balanced": True, "min_samples_leaf": 2, "max_depth": 8},
}

# (min, max, integer) per numeric field.
RANGES = {
    "xgb": {"learning_rate": (0.001, 1.0, False), "max_depth": (1, 10, True),
            "min_child_weight": (1.0, 20.0, False)},
    "rf": {"min_samples_leaf": (1, 20, True), "max_depth": (1, 30, True)},
}

# Share of past students kept out of training to test the model: 80/20 or 70/30. The admin chooses it;
# Auto-tune never does, because picking the split with the best score would only flatter the result.
TEST_SIZES = (0.2, 0.3)
DEFAULT_TEST_SIZE = 0.2


def split_text(test_size: float) -> str:
    return f"{round((1 - test_size) * 100)}/{round(test_size * 100)}"


def clean_test_size(raw) -> float | None:
    """None stays None (keep the subject's current split). Raises ValueError for anything not offered."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw not in TEST_SIZES:
        raise ValueError("The train/test split must be 80/20 or 70/30.")
    return float(raw)


SUGGESTIONS = {
    "xgb": {"balanced": [False, True], "learning_rate": [0.01, 0.03, 0.05, 0.1, 0.2],
            "max_depth": [2, 3, 4, 5, 6], "min_child_weight": [1.0, 3.0, 5.0, 10.0]},
    "rf": {"balanced": [False, True], "min_samples_leaf": [1, 2, 4, 8],
           "max_depth": [None, 3, 5, 8, 12]},
}

LABELS = {"balanced": "Class balancing", "learning_rate": "Learning rate", "max_depth": "Tree depth",
          "min_child_weight": "Min child weight", "min_samples_leaf": "Min samples per leaf"}
MODEL_NAMES = {"xgb": "XGBoost", "rf": "Random Forest"}

# Fields that may be left blank, meaning "no limit".
NULLABLE = {("rf", "max_depth")}

FIXED_XGB = dict(
    objective="multi:softprob", num_class=N_CLASSES, eval_metric="mlogloss", tree_method="hist",
    n_estimators=300, subsample=0.9, colsample_bytree=0.9, reg_lambda=1,
    # Single thread: multi-threaded fit hung on this Windows/Python setup (OpenMP),
    # and one thread keeps results reproducible per seed.
    n_jobs=1,
)
FIXED_RF = dict(n_estimators=300, max_features=0.5)


def _number(kind: str, field: str, value):
    label = f"{MODEL_NAMES[kind]} {LABELS[field]}"
    lo, hi, integer = RANGES[kind][field]
    if (kind, field) in NULLABLE and (value is None or (isinstance(value, str) and not value.strip())):
        return None
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label}: enter a number from {lo:g} to {hi:g}.")
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            raise ValueError(f"{label}: enter a number from {lo:g} to {hi:g}.") from None
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}: enter a number from {lo:g} to {hi:g}.")
    if integer:
        if float(value) != int(value):
            raise ValueError(f"{label}: enter a whole number from {lo:g} to {hi:g}.")
        value = int(value)
    else:
        value = float(value)
    if not lo <= value <= hi:
        raise ValueError(f"{label}: must be from {lo:g} to {hi:g}.")
    return value


def validate_model(kind: str, raw: dict) -> dict:
    if kind not in RANGES:
        raise ValueError(f"Unknown model {kind!r}.")
    if not isinstance(raw, dict):
        raise ValueError(f"{MODEL_NAMES[kind]}: settings are missing.")
    expected = {"balanced", *RANGES[kind]}
    unknown = set(raw) - expected
    if unknown:
        raise ValueError(f"{MODEL_NAMES[kind]}: unknown setting(s) {', '.join(sorted(unknown))}.")
    missing = expected - set(raw)
    if missing:
        raise ValueError(f"{MODEL_NAMES[kind]}: missing {', '.join(LABELS[m] for m in sorted(missing))}.")
    if not isinstance(raw["balanced"], bool):
        raise ValueError(f"{MODEL_NAMES[kind]} {LABELS['balanced']}: must be On or Off.")
    out = {"balanced": raw["balanced"]}
    for field in RANGES[kind]:
        out[field] = _number(kind, field, raw[field])
    return out


def validate_settings(raw: dict, with_rf: bool) -> Settings:
    if not isinstance(raw, dict):
        raise ValueError("Settings are missing.")
    out = {"xgb": validate_model("xgb", raw.get("xgb"))}
    if with_rf:
        out["rf"] = validate_model("rf", raw.get("rf"))
    return out


def build_estimator(kind: str, one_model: dict, seed: int):
    params = {k: v for k, v in one_model.items() if k != "balanced"}
    if kind == "xgb":
        return XGBClassifier(**FIXED_XGB, **params, random_state=seed)
    return RandomForestClassifier(**FIXED_RF, **params, random_state=seed, n_jobs=-1)


def sample_weight(one_model: dict, y):
    return compute_sample_weight("balanced", y) if one_model.get("balanced") else None
