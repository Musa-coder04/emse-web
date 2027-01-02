# Background worker that runs one Auto-tune job.
from __future__ import annotations

import argparse
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run_job(job_id: int, n_per_model: int | None = None) -> None:
    # Run the job and save its result.
    from flask import current_app

    from app.db_models import Subject, TuningJob, db
    from app import steps
    from app.services import audit, current_settings, dataset_frame, note_scores, register_search_result
    from app.tuning import DATASETS_CHANGED, DISCARD_MSG, LEVELS, new_limit
    from ml.params import DEFAULT_TEST_SIZE
    from ml.tune import search

    job = db.session.get(TuningJob, job_id)
    if job is None or job.jobState != "running":
        return
    note = steps.open_log(f"tune-{job_id}", fresh=False)  # started by start_auto_tune
    try:
        subject = db.session.get(Subject, job.subID)
        coursework_only = subject.subAssessType == "C"

        # The split chosen by the admin
        test_size = (job.jobSettings or {}).get("testSize", DEFAULT_TEST_SIZE)

        def progress(done, total):
            # Save the progress after each combination.
            job.jobProgressDone, job.jobProgressTotal = done, total
            job.jobTimeoutSec = new_limit(job)  # Extend the time limit
            db.session.commit()

        # Run the search
        result = search(dataset_frame(job.jobDatasetIDs), subject.subNumSlots, current_settings(subject),
                        n_per_model or LEVELS[job.jobLevel], coursework_only, progress=progress, note=note,
                        test_size=test_size)
        note_scores(note, result.metrics)
        db.session.commit()  # Commit, so the next read is up to date
        db.session.refresh(job)
        if job.jobState != "running":  # Stopped while finishing
            return
        if job.jobNote == DATASETS_CHANGED:
            job.jobState, job.jobEndedAt = "discarded", datetime.now()
            db.session.commit()
            note(DISCARD_MSG, bad=True)
            return
        x, r = register_search_result(subject, job.jobDatasetIDs, result, current_app.config["ARTIFACT_ROOT"])
        # Finish only if the job was not stopped or changed meanwhile
        finished = TuningJob.query.filter(
            TuningJob.jobID == job_id, TuningJob.jobState == "running", TuningJob.jobNote.is_(None)
        ).update({"jobState": "done", "jobEndedAt": datetime.now(),
                  "xgbModelID": x.modelID, "rfModelID": r.modelID if r else None,
                  "jobSettings": result.settings,
                  "jobSecPerCandidate": round(result.seconds_per_candidate, 3)}, synchronize_session=False)
        if not finished:
            TuningJob.query.filter_by(jobID=job_id, jobState="running").update(
                {"jobState": "discarded", "jobEndedAt": datetime.now()}, synchronize_session=False)
            db.session.commit()
            note("Results discarded.", bad=True)
            return
        db.session.expire_all()
        job = db.session.get(TuningJob, job_id)
        audit(job.userID, "AUTO_TUNE_DONE", "tuning_job", job.jobID,
              {"subID": job.subID, "version": x.modelVersion, "settings": result.settings})
        db.session.commit()
        note(f"Saved as version {x.modelVersion}. It is not in use until you click Apply Model")
    except Exception as err:
        traceback.print_exc()
        db.session.rollback()
        job = db.session.get(TuningJob, job_id)
        job.jobState, job.jobEndedAt = "failed", datetime.now()
        job.jobError = f"Auto-tune failed: {err}"[:255]
        audit(job.userID, "AUTO_TUNE_FAILED", "tuning_job", job.jobID, {"error": job.jobError})
        db.session.commit()
        note("Stopped: Auto-tune failed.", bad=True)


def main(argv=None) -> None:
    # Run as a separate process, started by app/tuning.py.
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
