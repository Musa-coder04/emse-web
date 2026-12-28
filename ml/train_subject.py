"""Train one subject's models: 1 XGBoost (serves) + 1 Random Forest (baseline).

Pipeline (locked decisions, see CLAUDE.md):
  0. Records without both CM1 and CM2 are left out: one mark alone cannot show how
     a result develops. (Predictions still start from CM1, see step 2.)
  1. Stratified train/test split on the tier label. Split happens FIRST so no
     student's masked copies leak into the test set.
  2. Masking augmentation on TRAIN rows only: each train row is copied once per
     checkpoint k = 1..K with CM slots after k set to NaN (cumulative cutoff).
     One model therefore learns every checkpoint.
  3. Test rows are evaluated at every checkpoint k = 1..K (accuracy, macro F1,
     n rows). K = number of CM slots the data actually populates. Slots after
     K get NO metrics (nothing is fabricated for them).
  4. Random Forest gets the same masked training and the same per-checkpoint
     evaluation, so the comparison with XGBoost is fair.
  5. Both models take their settings from ml.params (see that module); the
     settings used are recorded in meta.json.

Usage (UCI proxy):
  python ml/train_subject.py --subject POR101 --uci path/to/student-por.csv
Usage (dataset CSV already in CM column format):
  python ml/train_subject.py --subject POR101 --csv path/to/records.csv

Artifacts go to app/ml_models/artifacts/<SUBJECT>/v<N>/ (new version per run):
  xgb.json, rf.joblib, meta.json, metrics.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import namedtuple
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml_models.features import (  # noqa: E402
    BEHAVIOURAL_COLS, CM_COLS, MIN_TRAIN_SLOTS, TARGET_COL, TIER_LABELS,
    feature_names, mark_to_tier, mask_to_checkpoint,
)
from ml.params import DEFAULT_SETTINGS, build_estimator, sample_weight, split_text  # noqa: E402

DEFAULT_ARTIFACT_ROOT = ROOT / "app" / "ml_models" / "artifacts"


# ---------------------------------------------------------------- loading
def load_uci(path: str | Path) -> pd.DataFrame:
    """UCI student-por/mat CSV -> EMSE column names.
    G1 -> CM1, G2 -> CM2, G3 -> final_mark (terminal-outcome proxy).
    activities comes from UCI 'activities' (extra-curricular yes/no)."""
    raw = pd.read_csv(path, sep=None, engine="python")
    return pd.DataFrame({
        "CM1": raw["G1"].astype(float),
        "CM2": raw["G2"].astype(float),
        "absences": raw["absences"].astype(float),
        "study_time": raw["studytime"].astype(float),
        "past_failures": raw["failures"].astype(float),
        "activities": (raw["activities"].str.strip().str.lower() == "yes").astype(float),
        TARGET_COL: raw["G3"].astype(float),
    })


def load_records_csv(path: str | Path) -> pd.DataFrame:
    """CSV already using EMSE names: CM1..CM5, absences, study_time,
    past_failures, activities, final_mark (CM3-CM5 may be missing)."""
    df = pd.read_csv(path)
    missing = [c for c in BEHAVIOURAL_COLS + [TARGET_COL, "CM1", "CM2"] if c not in df.columns]
    if missing:
        raise ValueError(f"CSV is missing columns: {missing}")
    return df


def populated_slots(df: pd.DataFrame) -> int:
    """K = how many CM slots the data populates. Must be a prefix CM1..CMK."""
    k = 0
    for col in CM_COLS:
        if col in df.columns and df[col].notna().any():
            k += 1
        else:
            break
    for col in CM_COLS[k:]:
        if col in df.columns and df[col].notna().any():
            raise ValueError(f"{col} has data but an earlier CM slot is empty")
    if k == 0:
        raise ValueError("CM1 has no data")
    return k


# ---------------------------------------------------------------- training
Split = namedtuple("Split", "cols k_max X_tr X_te y_tr y_te counts")


def make_split(df: pd.DataFrame, num_slots: int, seed: int = 42, test_size: float = 0.2,
               min_per_tier: int = 2) -> Split:
    """Stratified train/test split on the tier label (done before any masking).
    Uses only records that have at least two carry marks (CM1 and CM2)."""
    k_max = populated_slots(df)
    if k_max < MIN_TRAIN_SLOTS:
        raise ValueError("training needs at least two carry marks (CM1 and CM2)")
    df = df[df[CM_COLS[:MIN_TRAIN_SLOTS]].notna().all(axis=1)]
    if k_max > num_slots:
        raise ValueError(f"data has {k_max} CM slots but the subject has {num_slots}")
    cols = feature_names(k_max)
    X = df[cols].astype(float)
    y = df[TARGET_COL].map(mark_to_tier).astype(int)
    counts = y.value_counts().reindex(list(TIER_LABELS), fill_value=0)
    if (counts < min_per_tier).any():
        raise ValueError(f"every tier needs at least {min_per_tier} rows to stratify: {counts.to_dict()}")
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=test_size, stratify=y, random_state=seed)
    return Split(cols, k_max, X_tr, X_te, y_tr, y_te, counts)


def note_skipped(note, df: pd.DataFrame, split: Split) -> None:
    skipped = len(df) - len(split.X_tr) - len(split.X_te)
    if skipped:
        note(f"Left out {skipped} record{'' if skipped == 1 else 's'} without both CM1 and CM2")


def fit_masked(kind: str, one_model: dict, X: pd.DataFrame, y: pd.Series, k_max: int, seed: int):
    """Fit one model on the checkpoint-masked augmentation of (X, y)."""
    X_aug = pd.concat([mask_to_checkpoint(X, k) for k in range(1, k_max + 1)], ignore_index=True)
    y_aug = pd.concat([y] * k_max, ignore_index=True)
    model = build_estimator(kind, one_model, seed)
    model.fit(X_aug, y_aug, sample_weight=sample_weight(one_model, y_aug))
    return model


def _metrics(y_true, y_pred) -> dict:
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro",
                                   labels=list(TIER_LABELS), zero_division=0)),
        "n_rows": int(len(y_true)),
    }


def evaluate(model, X_te: pd.DataFrame, y_te: pd.Series, k_max: int) -> dict[str, dict]:
    """Score a model at every checkpoint 1..k_max on (masked) test rows."""
    return {str(k): _metrics(y_te, model.predict(mask_to_checkpoint(X_te, k)))
            for k in range(1, k_max + 1)}


def build_meta(split: Split, num_slots: int, settings: dict, xgb, rf,
               seed: int, test_size: float) -> dict:
    return {
        "feature_names": split.cols,
        "cm_slots_trained": split.k_max,  # checkpoints the model has evidence for
        "subject_num_slots": num_slots,   # subNumSlots; slots > cm_slots_trained have no metrics
        "tier_labels": {str(k): v for k, v in TIER_LABELS.items()},
        "random_seed": seed,
        "test_size": test_size,
        "n_rows_total": int(len(split.X_tr) + len(split.X_te)),
        "n_rows_train": int(len(split.X_tr)),
        "n_rows_train_augmented": int(len(split.X_tr) * split.k_max),
        "n_rows_test": int(len(split.X_te)),
        "class_counts": {str(k): int(v) for k, v in split.counts.items()},
        "settings": settings,
        "xgb_params": {k: v for k, v in xgb.get_params().items() if v is not None},
        "rf_params": None if rf is None else rf.get_params(),
        "rf_training": None if rf is None else "masked",
        "trained_at": dt.datetime.now().isoformat(timespec="seconds"),
    }


def train(df: pd.DataFrame, num_slots: int, settings: dict = DEFAULT_SETTINGS, seed: int = 42,
          test_size: float = 0.2, with_baseline: bool = True, note=lambda text: None):
    """Returns (xgb_model, rf_model, meta, metrics). Nothing is written here.
    with_baseline=False skips the Random Forest (coursework-only subjects): rf_model
    is None and metrics["random_forest"] is empty. note(text) is called as each step starts."""
    split = make_split(df, num_slots, seed, test_size)
    note_skipped(note, df, split)
    note(f"Split {split_text(test_size)}: learning from {len(split.X_tr)} records, testing on the other {len(split.X_te)}")
    note("Training XGBoost…")
    xgb = fit_masked("xgb", settings["xgb"], split.X_tr, split.y_tr, split.k_max, seed)
    rf, rf_metrics = None, {}
    if with_baseline:
        note("Training the Random Forest baseline…")
        rf = fit_masked("rf", settings["rf"], split.X_tr, split.y_tr, split.k_max, seed)
        rf_metrics = evaluate(rf, split.X_te, split.y_te, split.k_max)
    note("Testing on the records that were set aside…")
    metrics = {"xgboost": evaluate(xgb, split.X_te, split.y_te, split.k_max), "random_forest": rf_metrics}
    used = {"xgb": settings["xgb"], **({"rf": settings["rf"]} if with_baseline else {})}
    meta = build_meta(split, num_slots, used, xgb, rf, seed, test_size)
    return xgb, rf, meta, metrics


# ---------------------------------------------------------------- saving
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def next_version(subject_dir: Path) -> int:
    existing = [int(p.name[1:]) for p in subject_dir.glob("v*") if p.name[1:].isdigit()]
    return max(existing, default=0) + 1


def save(subject: str, xgb, rf, meta: dict, metrics: dict,
         artifact_root: Path = DEFAULT_ARTIFACT_ROOT, version: int | None = None) -> dict:
    """Writes a new versioned artifact folder. Returns paths and hashes for
    the ml_model rows (paths are relative to artifact_root)."""
    artifact_root = Path(artifact_root)
    subject_dir = artifact_root / subject
    subject_dir.mkdir(parents=True, exist_ok=True)
    version = version or next_version(subject_dir)
    out = subject_dir / f"v{version}"
    out.mkdir(exist_ok=False)

    xgb_path, rf_path = out / "xgb.json", out / "rf.joblib"
    xgb.get_booster().save_model(str(xgb_path))
    if rf is not None:
        joblib.dump(rf, rf_path)

    meta = {**meta, "subject": subject, "version": version}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))

    rel = lambda p: p.relative_to(artifact_root).as_posix()  # noqa: E731
    return {
        "version": version,
        "xgb": {"path": rel(xgb_path), "sha256": sha256_file(xgb_path)},
        "rf": None if rf is None else {"path": rel(rf_path), "sha256": sha256_file(rf_path)},
        "dir": out,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--subject", required=True, help="subject code, used as the artifact folder name")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--uci", help="UCI student-por/mat CSV")
    src.add_argument("--csv", help="CSV in EMSE column format")
    ap.add_argument("--num-slots", type=int, default=None,
                    help="subNumSlots for the subject (default: slots populated by the data)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--artifact-root", type=Path, default=DEFAULT_ARTIFACT_ROOT)
    args = ap.parse_args(argv)

    df = load_uci(args.uci) if args.uci else load_records_csv(args.csv)
    num_slots = args.num_slots or populated_slots(df)
    xgb, rf, meta, metrics = train(df, num_slots, seed=args.seed, test_size=args.test_size)
    saved = save(args.subject, xgb, rf, meta, metrics, artifact_root=args.artifact_root)

    print(f"Saved {args.subject} v{saved['version']} -> {saved['dir']}")
    print("XGBoost (masked test rows per checkpoint):")
    for k, m in metrics["xgboost"].items():
        print(f"  CM{k}: acc={m['accuracy']:.3f}  macroF1={m['macro_f1']:.3f}  n={m['n_rows']}")
    for k in range(meta["cm_slots_trained"] + 1, num_slots + 1):
        print(f"  CM{k}: no data in this dataset, no metrics")
    print("Random Forest baseline (masked test rows per checkpoint):")
    for k, m in metrics["random_forest"].items():
        print(f"  CM{k}: acc={m['accuracy']:.3f}  macroF1={m['macro_f1']:.3f}  n={m['n_rows']}")


if __name__ == "__main__":
    main()
