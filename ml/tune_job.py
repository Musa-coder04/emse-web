"""Auto-tune worker: runs one tuning_job in its own process.

    python -m ml.tune_job --job <jobID>

Started by app.tuning.launch_process. Writes progress to the job row after every
candidate, then registers the winners as inactive model versions.
"""
from __future__ import annotations

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run_job(job_id: int, n_per_model: int | None = None) -> None:
    """Run inside an app context. n_per_model overrides the level (tests only)."""
    from flask import current_app

    from app.db_models import Subject, TuningJob, db
    from app.services import audit, current_settings, dataset_frame, register_search_result
    from app.tuning import DATASETS_CHANGED, LEVELS
    from ml.tune import search

    job = db.session.get(TuningJob, job_id)
    if job is None or job.jobState != "running":
        return
    try:
        subject = db.session.get(Subject, job.subID)
        coursework_only = subject.subAssessType == "C"

        def progress(done, total):
            job.jobProgressDone, job.jobProgressTotal = done, total
            db.session.commit()

        result = search(dataset_frame(job.jobDatasetIDs), subject.subNumSlots, current_settings(subject),
                        n_per_model or LEVELS[job.jobLevel], coursework_only, progress=progress)
        db.session.refresh(job)
        if job.jobState != "running":  # reaped (timeout) while finishing
            return
        if job.jobNote == DATASETS_CHANGED:
            job.jobState, job.jobEndedAt = "discarded", datetime.now()
            db.session.commit()
            return
        x, r = register_search_result(subject, job.jobDatasetIDs, result, current_app.config["ARTIFACT_ROOT"])
        job = db.session.get(TuningJob, job_id)
        job.jobState, job.jobEndedAt = "done", datetime.now()
        job.xgbModelID, job.rfModelID = x.modelID, (r.modelID if r else None)
        job.jobSettings, job.jobSecPerCandidate = result.settings, round(result.seconds_per_candidate, 3)
        audit(job.userID, "AUTO_TUNE_DONE", "tuning_job", job.jobID,
              {"subID": job.subID, "version": x.modelVersion, "settings": result.settings})
        db.session.commit()
    except Exception as err:
        traceback.print_exc()
        db.session.rollback()
        job = db.session.get(TuningJob, job_id)
        job.jobState, job.jobEndedAt = "failed", datetime.now()
        job.jobError = f"Auto-tune failed: {err}"[:255]
        audit(job.userID, "AUTO_TUNE_FAILED", "tuning_job", job.jobID, {"error": job.jobError})
        db.session.commit()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Run one Auto-tune job.")
    ap.add_argument("--job", type=int, required=True)
    args = ap.parse_args(argv)
    from app import create_app
    app = create_app()
    with app.app_context():
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] job {args.job} starting", flush=True)
        run_job(args.job)
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] job {args.job} finished", flush=True)


if __name__ == "__main__":
    main()
