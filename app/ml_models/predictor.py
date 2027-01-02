# Load a subject's XGBoost model, predict a tier and explain it with SHAP.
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

# Allow blank behavioural values (XGBoost handles missing values)
ALLOW_MISSING_BEHAVIOURAL = True


class PredictionError(ValueError):
    # The input can't be predicted.
    pass


@dataclass(frozen=True)
class LoadedModel:
    # A model file with its details.
    booster: xgb.Booster
    meta: dict
    path: Path

    @property
    def cm_slots_trained(self) -> int:
        # Number of carry marks the model was trained on.
        return int(self.meta["cm_slots_trained"])

    @property
    def feature_names(self) -> list[str]:
        # Input columns the model expects, in order.
        return list(self.meta["feature_names"])


def _sha256(path: Path) -> str:
    # Fingerprint of a file, to detect changes.
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=32)
def _load_cached(path_str: str, sha256: str) -> LoadedModel:
    # Load a model once and keep it in memory.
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
    # Load a model file and check its hash.
    return _load_cached(str((Path(artifact_root) / relative_path).resolve()), sha256)


def resolve_checkpoint(carry_marks: dict[int, float]) -> int:
    # Checkpoint = the highest carry mark entered, with no gaps.
    if not carry_marks:
        raise PredictionError("no carry marks entered; CM1 is required")
    k = max(carry_marks)
    gaps = [s for s in range(1, k + 1) if carry_marks.get(s) is None]
    if gaps:
        raise PredictionError(f"CM{k} is entered but CM{', CM'.join(map(str, gaps))} is missing")
    return k


def build_row(model: LoadedModel, carry_marks: dict[int, float],
              behaviour: dict[str, float | None], checkpoint: int) -> np.ndarray:
    # Build one input row, masked to the checkpoint.
    if checkpoint > model.cm_slots_trained:
        # Refuse carry marks the model was never trained on
        raise PredictionError(
            f"checkpoint CM{checkpoint} is beyond this model's training data "
            f"(trained up to CM{model.cm_slots_trained})")
    # Blank out the marks after the checkpoint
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
    # Return the tier, probabilities, SHAP values and inputs used.
    checkpoint = checkpoint or resolve_checkpoint(carry_marks)
    row = build_row(model, carry_marks, behaviour, checkpoint)
    dm = xgb.DMatrix(row, feature_names=model.feature_names, missing=np.nan)

    # The tier with the highest probability wins
    probs = model.booster.predict(dm)[0]                       # (n_classes,)
    tier = int(np.argmax(probs))
    # SHAP: how much each input pushed the prediction
    contribs = model.booster.predict(dm, pred_contribs=True)  # (1, n_classes, n_features + 1)
    contribs = np.asarray(contribs).reshape(N_CLASSES, len(model.feature_names) + 1)
    cls = contribs[tier]

    def clean(v):
        # Turn NaN into None so it can be saved as JSON.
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
    # Also keep the SHAP values for the next tier up
    if tier + 1 < N_CLASSES:
        nxt = contribs[tier + 1]
        shap_payload["next_class"] = {
            "class_index": tier + 1,
            "class_label": TIER_LABELS[tier + 1],
            "values": [round(float(v), 6) for v in nxt[:-1]],
            "base_value": round(float(nxt[-1]), 6),
        }
    # Keep the exact inputs used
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
    # Rescale a mark to 0-20.
    if slot_max <= 0:
        raise PredictionError("slot max must be positive")
    if not 0 <= mark <= slot_max:
        raise PredictionError(f"mark {mark} is outside 0-{slot_max}")
    return mark / slot_max * 20.0
