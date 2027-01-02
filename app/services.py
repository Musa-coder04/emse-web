# Prediction, harvest and training logic used by the routes.
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from flask import current_app

from .db_models import (
    AuditLog, CarryMark, Dataset, DatasetRecord, Enrollment, MlModel,
    ModelEvaluation, Prediction, SubjectOffering, db,
)
from .ml_models import predictor
from .ml_models.features import CM_COLS, TARGET_COL

from .records import final_max, final_to_scale_20, slot_max_map, to_scale_20


def audit(user_id: int, action: str, entity_type=None, entity_id=None, detail=None):
    # Add a line to the audit log.
    db.session.add(AuditLog(userID=user_id, logAction=action, logEntityType=entity_type,
                            logEntityID=None if entity_id is None else str(entity_id),
                            logDetail=detail))


# prediction
def active_model(sub_id: int) -> MlModel | None:
    # The subject's XGBoost model in use.
    return MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=True).first()


def run_prediction(enrollment: Enrollment, actor_id: int) -> Prediction:
    # Predict one student and keep the old prediction as history.
    sub_id = enrollment.offering.subID
    subject = enrollment.offering.subject
    # Cases where no prediction is made
    if enrollment.offering.offerClosedAt is not None:
        raise predictor.PredictionError("this class is closed")
    if enrollment.enrStatus == "W":
        raise predictor.PredictionError("withdrawn from this subject")
    if enrollment.enrStatus == "C":
        raise predictor.PredictionError("already complete (final mark entered)")
    if subject.subAssessType == "C":
        entered = {cm.cmSlot for cm in enrollment.carry_marks}
        if entered and max(entered) >= subject.subNumSlots:
            raise predictor.PredictionError(
                "all coursework is in; for a coursework-only subject the carry marks already settle "
                "the result, so no prediction is made")
    model_row = active_model(sub_id)
    if model_row is None:
        raise predictor.PredictionError("this subject has no active XGBoost model yet")

    # Convert to 0-20 for the model; keep the raw marks as a record
    maxes = slot_max_map(enrollment.offering.subject)
    carry = {cm.cmSlot: predictor.scale_to_20(float(cm.cmMark), float(maxes[cm.cmSlot]))
             for cm in enrollment.carry_marks}
    behaviour = {
        "absences": enrollment.enrAbsences,
        "study_time": enrollment.enrStudyTime,
        "past_failures": enrollment.enrPastFailures,
        "activities": enrollment.enrActivities,
    }
    # Load the model and predict
    model = predictor.load_model(current_app.config["ARTIFACT_ROOT"],
                                 model_row.modelArtifactPath, model_row.modelArtifactSha256)
    result = predictor.predict(model, carry, behaviour)
    shap_payload = {**result["shap"], "probabilities": result["probabilities"]}
    result["inputs_snapshot"]["raw_carry_marks"] = {
        f"CM{cm.cmSlot}": {"mark": float(cm.cmMark), "max": float(maxes[cm.cmSlot])}
        for cm in enrollment.carry_marks if cm.cmSlot <= result["checkpoint"]}

    Prediction.query.filter_by(
        userID=enrollment.userID, offerID=enrollment.offerID,
        predCheckpoint=result["checkpoint"], predIsCurrent=True,
    ).update({"predIsCurrent": False})
    db.session.flush()  # Retire the old current prediction first
    pred = Prediction(
        userID=enrollment.userID, offerID=enrollment.offerID, modelID=model_row.modelID,
        predCheckpoint=result["checkpoint"], predTier=result["tier"],
        predShap=shap_payload, predInputsSnapshot=result["inputs_snapshot"],
        predIsCurrent=True,
    )
    db.session.add(pred)
    audit(actor_id, "RUN_PREDICTION", "enrollment", f"{enrollment.userID}|{enrollment.offerID}",
          {"checkpoint": result["checkpoint"], "tier": result["tier"], "modelID": model_row.modelID})
    db.session.commit()
    return pred


# closing a class
def close_offering(off, actor_id: int) -> str | None:
    # Close a class once every student is complete or withdrawn.
    import datetime as dt
    if off.offerClosedAt is not None:
        return "This class is already closed."
    rows = Enrollment.query.filter_by(offerID=off.offerID).all()
    if not rows:
        return "This class has no students. Delete or release it instead of closing it."
    ongoing = [e for e in rows if e.enrStatus == "O"]
    if ongoing:
        return (f"{len(ongoing)} student{'s are' if len(ongoing) != 1 else ' is'} still ongoing. "
                "Enter their final marks or mark them withdrawn first.")
    off.offerClosedAt = dt.datetime.now().replace(microsecond=0)
    audit(actor_id, "CLOSE_OFFERING", "subject_offering", off.offerID,
          {"students": len(rows), "withdrawn": sum(e.enrStatus == "W" for e in rows)})
    return None


# harvest
def harvest(sub_id: int, admin_id: int) -> Dataset | None:
    # Copy finished students into a new de-identified dataset.
    rows = (Enrollment.query.join(SubjectOffering)
            .filter(SubjectOffering.subID == sub_id,
                    Enrollment.enrFinalMark.isnot(None),
                    Enrollment.harvestedDsID.is_(None))
            .all())
    rows = [e for e in rows if {1, 2} <= {cm.cmSlot for cm in e.carry_marks}]  # training needs CM1 and CM2
    if not rows:
        return None
    ds = Dataset(subID=sub_id, uploadedBy=admin_id, dsSource="H", dsRowCount=len(rows))
    db.session.add(ds)
    db.session.flush()
    subject = rows[0].offering.subject
    maxes, fmax = slot_max_map(subject), final_max(subject)
    for rec_no, e in enumerate(rows, start=1):
        # dataset_record is on the 0-20 scale, like every training dataset
        cms = {cm.cmSlot: to_scale_20(cm.cmMark, maxes[cm.cmSlot]) for cm in e.carry_marks}
        db.session.add(DatasetRecord(
            dsID=ds.dsID, recNo=rec_no,
            recCm1=cms.get(1), recCm2=cms.get(2), recCm3=cms.get(3),
            recCm4=cms.get(4), recCm5=cms.get(5),
            recAbsences=e.enrAbsences, recStudyTime=e.enrStudyTime,
            recPastFailures=e.enrPastFailures, recActivities=e.enrActivities,
            recFinalMark=final_to_scale_20(e.enrFinalMark, fmax)))  # typed mark -> 0-20, rounded down
        e.harvestedDsID = ds.dsID
    audit(admin_id, "HARVEST_DATASET", "dataset", ds.dsID, {"subID": sub_id, "rows": len(rows)})
    db.session.commit()
    return ds


# training
def dataset_frame(ds_ids: list[int]) -> pd.DataFrame:
    # Load dataset records as a table for training.
    recs = DatasetRecord.query.filter(DatasetRecord.dsID.in_(ds_ids)).all()
    as_float = lambda v: None if v is None else float(v)  # noqa: E731
    return pd.DataFrame([{
        "CM1": as_float(r.recCm1), "CM2": as_float(r.recCm2), "CM3": as_float(r.recCm3),
        "CM4": as_float(r.recCm4), "CM5": as_float(r.recCm5),
        "absences": as_float(r.recAbsences), "study_time": as_float(r.recStudyTime),
        "past_failures": as_float(r.recPastFailures), "activities": as_float(r.recActivities),
        TARGET_COL: as_float(r.recFinalMark),
    } for r in recs], columns=CM_COLS + ["absences", "study_time", "past_failures",
                                         "activities", TARGET_COL], dtype=float)


def next_model_version(subject, artifact_root) -> int:
    # Next unused model version number.
    from ml.train_subject import next_version
    db_next = (db.session.query(db.func.max(MlModel.modelVersion))
               .filter_by(subID=subject.subID).scalar() or 0) + 1
    return max(db_next, next_version(Path(artifact_root) / subject.subCode))


def register_trained(sub_id: int, ds_id: int, saved: dict, meta: dict, metrics: dict,
                     activate: bool = True) -> tuple[MlModel, MlModel | None]:
    # Save the model and evaluation rows.
    version = saved["version"]
    # Only one XGBoost model can be in use
    if activate:
        MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=True) \
            .update({"modelIsActive": False})
        db.session.flush()
    rows = []
    for algo, key, active in (("X", "xgb", activate), ("R", "rf", False)):
        if saved[key] is None:
            rows.append(None)
            continue
        m = MlModel(subID=sub_id, dsID=ds_id, modelAlgorithm=algo, modelVersion=version,
                    modelIsActive=active, modelArtifactPath=saved[key]["path"],
                    modelArtifactSha256=saved[key]["sha256"],
                    modelRandomSeed=meta["random_seed"],
                    modelParams=(meta.get("settings") or {}).get(key))
        db.session.add(m)
        db.session.flush()
        # Save the scores at each checkpoint
        per_cp = metrics["xgboost" if algo == "X" else "random_forest"]
        for cp, vals in per_cp.items():
            for metric in ("accuracy", "macro_f1", "at_risk_recall"):
                if vals.get(metric) is None:   # no At Risk student in the test records
                    continue
                db.session.add(ModelEvaluation(modelID=m.modelID, evalCheckpoint=int(cp),
                                               evalMetric=metric, evalValue=vals[metric],
                                               evalNRows=vals["n_rows"]))
        rows.append(m)
    db.session.commit()
    return rows[0], rows[1]


def current_settings(subject) -> dict:
    # Settings the next training starts from.
    from ml.params import DEFAULT_SETTINGS
    out = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    x = active_model(subject.subID)
    if x is not None and x.modelParams:
        out["xgb"] = dict(x.modelParams)
        r = MlModel.query.filter_by(subID=subject.subID, modelAlgorithm="R",
                                    modelVersion=x.modelVersion).first()
        if r is not None and r.modelParams:
            out["rf"] = dict(r.modelParams)
    if subject.subAssessType == "C":
        out.pop("rf", None)
    return out


def model_meta(model, artifact_root) -> dict:
    # Read a model's meta.json.
    if model is None:
        return {}
    try:
        return json.loads(((Path(artifact_root) / model.modelArtifactPath).parent / "meta.json").read_text())
    except OSError:
        return {}


def current_test_size(subject, artifact_root) -> float:
    # Test share of the active model (20% by default).
    from ml.params import DEFAULT_TEST_SIZE
    return model_meta(active_model(subject.subID), artifact_root).get("test_size", DEFAULT_TEST_SIZE)


def note_scores(note, metrics: dict) -> None:
    # Log the scores at each checkpoint.
    for key, name in (("xgboost", "XGBoost"), ("random_forest", "Random Forest")):
        for k, m in sorted((metrics.get(key) or {}).items()):
            note(f"{name} at CM{k}: {m['macro_f1']:.1%} F1, {m['accuracy']:.1%} accuracy")


def train_subject_model(subject, ds_ids: list[int], artifact_root, settings: dict | None = None,
                        seed: int = 42, activate: bool = True, note=lambda text: None,
                        test_size: float | None = None):
    # Train, save and register a new model version.
    from ml.train_subject import save, train

    coursework_only = subject.subAssessType == "C"
    settings = settings or current_settings(subject)
    test_size = test_size or current_test_size(subject, artifact_root)
    df = dataset_frame(list(ds_ids))
    note(f"Loaded {len(df)} past student records from {len(ds_ids)} dataset{'' if len(ds_ids) == 1 else 's'}")
    xgb, rf, meta, metrics = train(df, subject.subNumSlots, settings,
                                   seed=seed, test_size=test_size, with_baseline=not coursework_only, note=note)
    meta["dataset_ids"] = list(ds_ids)
    # Skip the last checkpoint, where the marks already settle the result
    if coursework_only:
        dropped = metrics["xgboost"].pop(str(subject.subNumSlots), None)
        meta["coursework_only"] = True
        meta["coursework_only_last_checkpoint_not_evaluated"] = dropped is not None
    note_scores(note, metrics)
    note("Saving the model…")
    saved = save(subject.subCode, xgb, rf, meta, metrics, artifact_root=artifact_root,
                 version=next_model_version(subject, artifact_root))
    # With several datasets, record the newest
    x, r = register_trained(subject.subID, max(ds_ids), saved, meta, metrics, activate=activate)
    note(f"Saved as version {saved['version']}")
    return saved, meta, metrics, x, r


def register_search_result(subject, ds_ids: list[int], result, artifact_root):
    # Save an Auto-tune result as an inactive version.
    from ml.train_subject import save
    meta = {**result.meta, "dataset_ids": list(ds_ids)}
    if subject.subAssessType == "C":
        meta["coursework_only"] = True
    saved = save(subject.subCode, result.xgb, result.rf, meta, result.metrics,
                 artifact_root=artifact_root, version=next_model_version(subject, artifact_root))
    return register_trained(subject.subID, max(ds_ids), saved, meta, result.metrics, activate=False)


def models_overview(sub_id: int) -> dict:
    # Scores for the Model Configuration page.
    out = {"xgboost": [], "random_forest": []}
    for m in MlModel.query.filter_by(subID=sub_id).order_by(MlModel.modelVersion.desc()):
        evals = {}
        for ev in m.evaluations:
            evals.setdefault(ev.evalCheckpoint, {"n_rows": ev.evalNRows})[ev.evalMetric] = float(ev.evalValue)
        out["xgboost" if m.modelAlgorithm == "X" else "random_forest"].append({
            "modelID": m.modelID, "version": m.modelVersion, "active": m.modelIsActive,
            "trainedAt": m.modelTrainedAt.isoformat() if m.modelTrainedAt else None,
            "checkpoints": {f"CM{k}": v for k, v in sorted(evals.items())},
        })
    return out
