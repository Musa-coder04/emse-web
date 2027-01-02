# Start, track, apply and stop Auto-tune and training jobs.
from __future__ import annotations

import ctypes
import math
import subprocess
import sys
from datetime import datetime

from flask import current_app

from . import settings, steps
from .config import PROJECT_DIR
from .db_models import Dataset, MlModel, Subject, TuningJob, db
from .services import audit, current_settings, current_test_size, dataset_frame, train_subject_model

LEVELS = {"quick": 8, "standard": 24, "thorough": 48}
LEVEL_KEY = "autoTuneLevel"
DEFAULT_LEVEL = "standard"
DEFAULT_SEC_PER_CANDIDATE = 14.0
RECALL_DROP, RECALL_LOW = 0.05, 0.5  # At Risk recall: warn on this drop, or below this share
STALL_SEC = 1800   # Stop a run after this long without progress

BUSY = "Auto-tune is already running for {code}. Try again when it finishes."
TIMEOUT_MSG = "Auto-tune stopped making progress and was stopped"
NO_DATASET = "Upload or harvest a dataset for this subject first."
INTERRUPTED_MSG = "Auto-tune was interrupted"
STOPPED_MSG = "Auto-tune was stopped. The current model was not changed."
NOT_RUNNING_MSG = "This run has already ended."
DISCARD_MSG = "Results discarded: the datasets changed."
DATASETS_CHANGED = "datasets_changed"
STALE_MSG = "This result is no longer available. Reload the page."


class TuningBusy(Exception):
    # Another run is already going.
    pass


class TuningConflict(Exception):
    # The run or its result is no longer available.
    pass


# level and estimates
def get_level() -> str:
    # The chosen search level.
    saved = settings.get(LEVEL_KEY)
    return saved if saved in LEVELS else DEFAULT_LEVEL


def clean_level(level) -> str:
    # Check a level; None means the saved one.
    if level is None:
        return get_level()
    if not isinstance(level, str) or level not in LEVELS:
        raise ValueError(f"Unknown Auto-tune search level {level!r}.")
    return level


def set_level(level: str, user) -> None:
    # Save the search level for next time.
    level, old = clean_level(level), get_level()
    if level != old:
        settings.save(LEVEL_KEY, level, user, old)
        db.session.commit()


def sec_per_candidate(sub_id: int | None = None) -> float:
    # Average time per combination from past runs.
    q = (db.session.query(db.func.avg(TuningJob.jobSecPerCandidate))
         .filter(TuningJob.jobKind == "A", TuningJob.jobSecPerCandidate.isnot(None)))
    own = q.filter(TuningJob.subID == sub_id).scalar() if sub_id else None
    return float(own or q.scalar() or DEFAULT_SEC_PER_CANDIDATE)


def combinations(start: dict, level: str) -> dict[str, int]:
    # Combinations tried per model; Random Forest has fewer to choose from.
    from ml.tune import candidates
    return {kind: len(candidates(kind, start[kind], LEVELS[level])) for kind in start}


def total_candidates(subject, level: str) -> int:
    # Total combinations in a run.
    return sum(combinations(current_settings(subject), level).values())


def preview(subject, test_size: float | None = None, level: str | None = None) -> dict:
    # What an Auto-tune run would use, without starting it.
    from ml.train_subject import make_split
    from ml.tune import tune_allowed
    ds_ids = _active_ds_ids(subject.subID)
    if not ds_ids:
        raise ValueError(NO_DATASET)
    test_size = test_size or current_test_size(subject, current_app.config["ARTIFACT_ROOT"])
    df = dataset_frame(ds_ids)
    ok, why = tune_allowed(df, subject.subNumSlots, subject.subAssessType == "C", test_size)
    if not ok:
        raise ValueError(why)
    split = make_split(df, subject.subNumSlots, test_size=test_size)
    n_tune, n_test = len(split.X_tr), len(split.X_te)
    level = clean_level(level)
    combos = combinations(current_settings(subject), level)
    total = sum(combos.values())
    return {"records": {"total": n_tune + n_test, "tuning": n_tune, "test": n_test,
                        "skipped": len(df) - n_tune - n_test},
            "testSize": test_size, "level": level, "combinations": combos, "total": total,
            "estimateSec": math.ceil(total * sec_per_candidate(subject.subID))}


def risk_warning(new: dict, current: dict, balanced: bool) -> dict | None:
    # Warn if the new model misses more At Risk students, or misses most of them.
    def mean(scores, cps):
        # Average At Risk recall over these checkpoints.
        return sum(scores[cp]["at_risk_recall"] for cp in cps) / len(cps)
    has = lambda scores: {cp for cp, v in scores.items() if v.get("at_risk_recall") is not None}  # noqa: E731
    cps, both = has(new), has(new) & has(current)
    if not cps:
        return None
    # Finds clearly fewer than the current model
    if both and mean(current, both) - mean(new, both) >= RECALL_DROP:
        return {"why": "drop", "new": mean(new, both), "current": mean(current, both), "balanced": balanced}
    # Finds fewer than half
    if mean(new, cps) < RECALL_LOW:
        return {"why": "low", "new": mean(new, cps), "current": mean(current, both) if both else None,
                "balanced": balanced}
    return None


def seconds_left(job) -> int:
    # Estimated time left.
    pace = run_seconds(job) / job.jobProgressDone if job.jobProgressDone else sec_per_candidate(job.subID)
    return math.ceil(max(0, job.jobProgressTotal - job.jobProgressDone) * pace)


def run_seconds(job) -> float:
    # Seconds since the run started.
    return max(0.0, (datetime.now() - job.jobStartedAt).total_seconds())


def new_limit(job) -> int:
    # New time limit, extended after every combination.
    return math.ceil(run_seconds(job)) + STALL_SEC


# queries
def _active_ds_ids(sub_id: int, latest: bool = False) -> list[int]:
    # The subject's datasets that are not retired.
    q = Dataset.query.filter_by(subID=sub_id, dsIsRetired=False).order_by(Dataset.dsID)
    if latest:  # Lock the row and read its latest state
        q = q.with_for_update(read=True)
    return [d.dsID for d in q]


def running_job() -> TuningJob | None:
    # The run going on now, if any.
    for job in TuningJob.query.filter_by(jobState="running").order_by(TuningJob.jobID).all():
        reap(job)
        if job.jobState == "running":
            return job
    return None


def pending_job(sub_id: int) -> TuningJob | None:
    # The subject's result waiting to be applied.
    return (TuningJob.query.filter_by(subID=sub_id, jobState="done")
            .order_by(TuningJob.jobID.desc()).first())


def active_xgb(sub_id: int) -> MlModel | None:
    # The subject's XGBoost model in use.
    return MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=True).first()


def latest_job(sub_id: int) -> TuningJob | None:
    # The subject's most recent run.
    return TuningJob.query.filter_by(subID=sub_id).order_by(TuningJob.jobID.desc()).first()


# actions
def start_auto_tune(subject, user, test_size: float | None = None, level: str | None = None) -> TuningJob:
    # Start an Auto-tune run in the background.
    level = clean_level(level)
    from ml.tune import tune_allowed
    busy = running_job()
    if busy is not None:
        raise TuningBusy(BUSY.format(code=db.session.get(Subject, busy.subID).subCode))
    ds_ids = _active_ds_ids(subject.subID)
    if not ds_ids:
        raise ValueError(NO_DATASET)
    coursework_only = subject.subAssessType == "C"
    test_size = test_size or current_test_size(subject, current_app.config["ARTIFACT_ROOT"])
    ok, why = tune_allowed(dataset_frame(ds_ids), subject.subNumSlots, coursework_only, test_size)
    if not ok:
        raise ValueError(why)
    discard_pending(subject.subID, None)
    set_level(level, user)   # Remembered for the next run
    # Record the run, then start its process
    job = TuningJob(subID=subject.subID, jobKind="A", jobState="running", jobLevel=level,
                    jobProgressTotal=total_candidates(subject, level),
                    jobTimeoutSec=STALL_SEC,
                    jobDatasetIDs=ds_ids, jobSettings={"testSize": test_size}, userID=user.userID)
    db.session.add(job)
    db.session.commit()
    steps.open_log(f"tune-{job.jobID}")(f"Auto-tune started for {subject.subCode} ({level} search)")
    launcher = current_app.config.get("TUNING_LAUNCHER") or launch_process
    try:
        job.jobPid = launcher(job.jobID)
        job.jobProcStart = process_start_time(job.jobPid)
    except Exception as err:  # The process could not start
        job.jobState, job.jobError, job.jobEndedAt = "failed", f"Could not start Auto-tune: {err}"[:255], datetime.now()
        db.session.commit()
        raise
    audit(user.userID, "AUTO_TUNE_START", "tuning_job", job.jobID,
          {"subID": subject.subID, "level": level, "testSize": test_size, "datasets": ds_ids})
    db.session.commit()
    return job


def run_manual(subject, settings_raw: dict, user, note=steps.silent, test_size: float | None = None) -> TuningJob:
    # Train once with the admin's own settings; the result waits for Apply Model.
    from ml.params import validate_settings
    settings = validate_settings(settings_raw, with_rf=subject.subAssessType != "C")
    busy = running_job()
    if busy is not None and busy.subID == subject.subID:
        raise TuningBusy(BUSY.format(code=subject.subCode))
    ds_ids = _active_ds_ids(subject.subID)
    if not ds_ids:
        raise ValueError(NO_DATASET)
    discard_pending(subject.subID, None)
    _saved, _meta, _metrics, x, r = train_subject_model(
        subject, ds_ids, current_app.config["ARTIFACT_ROOT"], settings=settings, activate=False, note=note,
        test_size=test_size)
    changed = _active_ds_ids(subject.subID, latest=True) != ds_ids  # uploaded/retired while training
    job = TuningJob(subID=subject.subID, jobKind="M", jobState="discarded" if changed else "done",
                    jobNote=DATASETS_CHANGED if changed else None, jobProgressDone=1, jobProgressTotal=1,
                    jobDatasetIDs=ds_ids, xgbModelID=x.modelID, rfModelID=r.modelID if r else None,
                    jobSettings=settings, userID=user.userID, jobEndedAt=datetime.now())
    db.session.add(job)
    if changed:
        db.session.commit()
        raise TuningConflict(DISCARD_MSG)
    db.session.flush()
    audit(user.userID, "TRAIN_MANUAL", "tuning_job", job.jobID,
          {"subID": subject.subID, "version": x.modelVersion, "settings": settings, "testSize": _meta["test_size"]})
    db.session.commit()
    return job


def apply(job_id: int, sub_id: int, user) -> MlModel:
    # Put a waiting result into use; claimed in one update so it can't be applied twice.
    claimed = TuningJob.query.filter(
        TuningJob.jobID == job_id, TuningJob.subID == sub_id, TuningJob.jobState == "done",
        TuningJob.xgbModelID.isnot(None)).update({"jobState": "applied"}, synchronize_session=False)
    if claimed != 1:
        db.session.rollback()
        raise TuningConflict(STALE_MSG)
    db.session.expire_all()
    job = db.session.get(TuningJob, job_id)
    # Swap the model in use
    MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=True) \
        .update({"modelIsActive": False})
    db.session.flush()
    model = db.session.get(MlModel, job.xgbModelID)
    model.modelIsActive = True
    audit(user.userID, "APPLY_MODEL", "tuning_job", job.jobID,
          {"subID": sub_id, "version": model.modelVersion, "settings": job.jobSettings})
    db.session.commit()
    return model


def discard_pending(sub_id: int, note: str | None) -> None:
    # Discard the subject's waiting result, including one that just finished.
    TuningJob.query.filter_by(subID=sub_id, jobState="done").update(
        {"jobState": "discarded", "jobNote": note}, synchronize_session=False)
    if note == DATASETS_CHANGED:
        TuningJob.query.filter_by(subID=sub_id, jobState="running").update(
            {"jobNote": note}, synchronize_session=False)
    db.session.commit()
    db.session.expire_all()


def reap(job: TuningJob) -> None:
    # Stop a run that passed its time limit.
    if job.jobState != "running" or not job.jobTimeoutSec or job.jobStartedAt is None:
        return
    if run_seconds(job) <= job.jobTimeoutSec:
        return
    if _is_ours(job):  # Check it is still the same process
        kill_process(job.jobPid)
    job.jobState, job.jobError, job.jobEndedAt = "failed", TIMEOUT_MSG, datetime.now()
    audit(job.userID, "AUTO_TUNE_FAILED", "tuning_job", job.jobID, {"error": TIMEOUT_MSG})
    db.session.commit()
    steps.open_log(f"tune-{job.jobID}", fresh=False)(f"Stopped: {TIMEOUT_MSG}", bad=True)


def stop(job_id: int, sub_id: int, user) -> None:
    # Stop a running Auto-tune; one that just finished keeps its result.
    claimed = TuningJob.query.filter_by(jobID=job_id, subID=sub_id, jobKind="A", jobState="running").update(
        {"jobState": "interrupted", "jobError": STOPPED_MSG, "jobEndedAt": datetime.now()},
        synchronize_session=False)
    if claimed != 1:
        db.session.rollback()
        raise TuningConflict(NOT_RUNNING_MSG)
    audit(user.userID, "AUTO_TUNE_STOPPED", "tuning_job", job_id, {"subID": sub_id})
    db.session.commit()
    db.session.expire_all()
    job = db.session.get(TuningJob, job_id)
    if _is_ours(job):  # Check it is still the same process
        kill_process(job.jobPid)
    steps.open_log(f"tune-{job_id}", fresh=False)("Stopped by the admin", bad=True)


def sweep_interrupted() -> int:
    # Mark running jobs whose process is gone as interrupted.
    n = 0
    for job in TuningJob.query.filter_by(jobState="running").all():
        if not _is_ours(job):
            job.jobState, job.jobError, job.jobEndedAt = "interrupted", INTERRUPTED_MSG, datetime.now()
            steps.open_log(f"tune-{job.jobID}", fresh=False)(f"Stopped: {INTERRUPTED_MSG}", bad=True)
            n += 1
    db.session.commit()
    return n


# process control (Windows)
def launch_process(job_id: int) -> int:
    # Start the Auto-tune worker as a separate process.
    log_dir = PROJECT_DIR / "logs"
    log_dir.mkdir(exist_ok=True)
    log = open(log_dir / f"tune-{job_id}.log", "a", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen([sys.executable, "-m", "ml.tune_job", "--job", str(job_id)],
                            cwd=str(PROJECT_DIR), stdout=log, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, creationflags=flags)
    log.close()
    return proc.pid


def _is_ours(job: TuningJob) -> bool:
    # Check that the job's process is still running.
    if not job.jobPid or not pid_alive(job.jobPid):
        return False
    started = process_start_time(job.jobPid)
    return job.jobProcStart is None or started == job.jobProcStart


def process_start_time(pid: int) -> int | None:
    # Creation time of a process, or None if it is gone.
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        t = [ctypes.c_ulonglong() for _ in range(4)]
        ok = kernel32.GetProcessTimes(handle, *(ctypes.byref(x) for x in t))
        return int(t[0].value) if ok else None
    finally:
        kernel32.CloseHandle(handle)


def pid_alive(pid: int) -> bool:
    # Check that a process is running; os.kill(pid, 0) is unsafe on Windows.
    PROCESS_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x1000, 259
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def kill_process(pid: int) -> None:
    # End a process and its child processes.
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
