"""Serve one prediction: load the subject's XGBoost model, mask to the
checkpoint, predict the tier, explain it with SHAP.

The SHAP values come from XGBoost's built-in TreeSHAP (pred_contribs=True).
This is the same exact algorithm shap.TreeExplainer runs on an XGBoost model,
so we don't need the `shap` package at serve time. Values are in log-odds
(margin) space for the predicted class, and base_value + sum(values) equals
that class's raw margin.

This module knows nothing about Flask or the database. The prediction
service in app/services.py builds the inputs and stores the result.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import xgboost as xgb

from .features import BEHAVIOURAL_COLS, CM_COLS, N_CLASSES, TIER_LABELS, feature_names

# Open question in CLAUDE.md: null policy at prediction time for behavioural
# features. Current behaviour: a missing value is passed as NaN and XGBoost
# takes its learned "missing" branch. The UCI proxy has no missing behavioural
# values, so that branch was never trained on real gaps. Treat the result as
# provisional. Change this flag (or add imputation) once the policy is decided.
ALLOW_MISSING_BEHAVIOURAL = True


class PredictionError(ValueError):
    """Input can't be predicted (bad checkpoint, gap in CM slots, etc.)."""


@dataclass(frozen=True)
class LoadedModel:
    booster: xgb.Booster
    meta: dict
    path: Path

    @property
    def cm_slots_trained(self) -> int:
        return int(self.meta["cm_slots_trained"])

    @property
    def feature_names(self) -> list[str]:
        return list(self.meta["feature_names"])


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=32)
def _load_cached(path_str: str, sha256: str) -> LoadedModel:
    path = Path(path_str)
    if _sha256(path) != sha256:
        raise PredictionError(f"artifact hash mismatch for {path}; refusing to serve it")
    booster = xgb.Booster()
    booster.load_model(str(path))
    meta = json.loads((path.parent / "meta.json").read_text())
    if meta["feature_names"] != feature_names(int(meta["cm_slots_trained"])):
        raise PredictionError("meta.json feature order does not match features.py")
    return LoadedModel(booster=booster, meta=meta, path=path)


def load_model(artifact_root: Path, relative_path: str, sha256: str) -> LoadedModel:
    """relative_path and sha256 come from ml_model.modelArtifactPath / modelArtifactSha256."""
    return _load_cached(str((Path(artifact_root) / relative_path).resolve()), sha256)


def resolve_checkpoint(carry_marks: dict[int, float]) -> int:
    """Checkpoint = the highest CM slot entered. Slots 1..k must all be present
    (CM1 is mandatory, and the model only learned prefix patterns CM1..CMk)."""
    if not carry_marks:
        raise PredictionError("no carry marks entered; CM1 is required")
    k = max(carry_marks)
    gaps = [s for s in range(1, k + 1) if carry_marks.get(s) is None]
    if gaps:
        raise PredictionError(f"CM{k} is entered but CM{', CM'.join(map(str, gaps))} is missing")
    return k


def build_row(model: LoadedModel, carry_marks: dict[int, float],
              behaviour: dict[str, float | None], checkpoint: int) -> np.ndarray:
    """One input row in the model's column order, masked to the checkpoint.
    carry_marks must already be on the 0-20 scale."""
    if checkpoint > model.cm_slots_trained:
        # Open question: slots beyond what the training data populates.
        # We refuse rather than silently ignore CM marks the model never saw.
        raise PredictionError(
            f"checkpoint CM{checkpoint} is beyond this model's training data "
            f"(trained up to CM{model.cm_slots_trained})")
    values = {}
    for i, col in enumerate(CM_COLS, start=1):
        values[col] = float(carry_marks[i]) if i <= checkpoint else math.nan
    for col in BEHAVIOURAL_COLS:
        v = behaviour.get(col)
        if v is None and not ALLOW_MISSING_BEHAVIOURAL:
            raise PredictionError(f"{col} is missing")
        values[col] = math.nan if v is None else float(v)
    return np.array([[values[c] for c in model.feature_names]], dtype=float)


def predict(model: LoadedModel, carry_marks: dict[int, float],
            behaviour: dict[str, float | None], checkpoint: int | None = None) -> dict:
    """Returns everything the prediction row needs:
    tier, probabilities, SHAP payload (predShap) and inputs snapshot (predInputsSnapshot).
    The snapshot holds feature values only, no names or IDs."""
    checkpoint = checkpoint or resolve_checkpoint(carry_marks)
    row = build_row(model, carry_marks, behaviour, checkpoint)
    dm = xgb.DMatrix(row, feature_names=model.feature_names, missing=np.nan)

    probs = model.booster.predict(dm)[0]                       # (n_classes,)
    tier = int(np.argmax(probs))
    contribs = model.booster.predict(dm, pred_contribs=True)  # (1, n_classes, n_features + 1)
    contribs = np.asarray(contribs).reshape(N_CLASSES, len(model.feature_names) + 1)
    cls = contribs[tier]

    def clean(v):
        return None if v is None or (isinstance(v, float) and math.isnan(v)) else v

    shap_payload = {
        "method": "xgboost_tree_shap",
        "output_space": "log_odds",
        "class_index": tier,
        "class_label": TIER_LABELS[tier],
        "feature_names": model.feature_names,
        "values": [round(float(v), 6) for v in cls[:-1]],
        "base_value": round(float(cls[-1]), 6),
        "masked_features": [f for f, x in zip(model.feature_names, row[0]) if math.isnan(x)],
    }
    # Below On Track, also keep the SHAP for the tier just above, so the student view can say
    # what pushes toward the next tier (positive) and what holds them back (negative).
    if tier + 1 < N_CLASSES:
        nxt = contribs[tier + 1]
        shap_payload["next_class"] = {
            "class_index": tier + 1,
            "class_label": TIER_LABELS[tier + 1],
            "values": [round(float(v), 6) for v in nxt[:-1]],
            "base_value": round(float(nxt[-1]), 6),
        }
    snapshot = {
        "checkpoint": checkpoint,
        "features": {f: clean(float(x)) for f, x in zip(model.feature_names, row[0])},
        "model_version": model.meta.get("version"),
    }
    return {
        "tier": tier,
        "tier_label": TIER_LABELS[tier],
        "probabilities": {TIER_LABELS[i]: round(float(p), 4) for i, p in enumerate(probs)},
        "checkpoint": checkpoint,
        "shap": shap_payload,
        "inputs_snapshot": snapshot,
    }


def scale_to_20(mark: float, slot_max: float) -> float:
    """Carry marks are stored and modelled on 0-20. If a slot is marked out of
    something else, rescale before predicting."""
    if slot_max <= 0:
        raise PredictionError("slot max must be positive")
    if not 0 <= mark <= slot_max:
        raise PredictionError(f"mark {mark} is outside 0-{slot_max}")
    return mark / slot_max * 20.0
