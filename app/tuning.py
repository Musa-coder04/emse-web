"""Auto-tune and manual-train jobs: levels, estimates, starting, applying,
discarding, timeouts and the background process.

A job row (tuning_job) tracks every run. Auto-tune (kind A) runs in its own
Python process (ml/tune_job.py) so a slow or hung search never touches the web
process; manual training (kind M) runs inside the request. Candidate models are
saved as inactive ml_model versions; apply() activates one.
"""
from __future__ import annotations

import ctypes
import math
import subprocess
import sys
from datetime import datetime

from flask import current_app

from . import steps
from .config import PROJECT_DIR
from .db_models import Dataset, MlModel, Subject, SystemSetting, TuningJob, db
from .services import audit, current_settings, current_test_size, dataset_frame, train_subject_model

LEVELS = {"quick": 8, "standard": 24, "thorough": 48}
LEVEL_KEY = "autoTuneLevel"
DEFAULT_LEVEL = "standard"
DEFAULT_SEC_PER_CANDIDATE = 14.0
STALL_SEC = 1800   # a run is stopped only after this long without finishing a combination

BUSY = "Auto-tune is already running for {code}. Try again when it finishes."
TIMEOUT_MSG = "Auto-tune stopped making progress and was stopped"
INTERRUPTED_MSG = "Auto-tune was interrupted"
DISCARD_MSG = "Results discarded: the datasets changed."
DATASETS_CHANGED = "datasets_changed"
STALE_MSG = "This result is no longer available. Reload the page."


class TuningBusy(Exception):
    pass


class TuningConflict(Exception):
    pass


# ---------------------------------------------------------------- level and estimates
def get_level() -> str:
    row = db.session.get(SystemSetting, LEVEL_KEY)
    return row.setValue if row is not None and row.setValue in LEVELS else DEFAULT_LEVEL


def set_level(level: str, user) -> None:
    if level not in LEVELS:
        raise ValueError(f"Unknown Auto-tune search level {level!r}.")
    old = get_level()
    row = db.session.get(SystemSetting, LEVEL_KEY)
    if row is None:
        db.session.add(SystemSetting(setKey=LEVEL_KEY, setValue=level, userID=user.userID))
    else:
        row.setValue, row.userID = level, user.userID
    audit(user.userID, "SETTING_CHANGE", "system_setting", LEVEL_KEY, {"old": old, "new": level})
    db.session.commit()


def sec_per_candidate(sub_id: int | None = None) -> float:
    """Average from the subject's own past runs (bigger datasets take longer), else from every subject's."""
    q = (db.session.query(db.func.avg(TuningJob.jobSecPerCandidate))
         .filter(TuningJob.jobKind == "A", TuningJob.jobSecPerCandidate.isnot(None)))
    own = q.filter(TuningJob.subID == sub_id).scalar() if sub_id else None
    return float(own or q.scalar() or DEFAULT_SEC_PER_CANDIDATE)


def total_candidates(subject, level: str) -> int:
    from ml.tune import candidates
    start = current_settings(subject)
    return sum(len(candidates(kind, start[kind], LEVELS[level])) for kind in start)


def estimate_seconds(level: str, coursework_only: bool, sub_id: int | None = None) -> int:
    n = LEVELS[level] * (1 if coursework_only else 2)
    return math.ceil(n * sec_per_candidate(sub_id))


def seconds_left(job) -> int:
    """Rough time until a running Auto-tune has tried all its combinations, at its own speed so far."""
    pace = run_seconds(job) / job.jobProgressDone if job.jobProgressDone else sec_per_candidate(job.subID)
    return math.ceil(max(0, job.jobProgressTotal - job.jobProgressDone) * pace)


def run_seconds(job) -> float:
    return max(0.0, (datetime.now() - job.jobStartedAt).total_seconds())


def new_limit(job) -> int:
    """jobTimeoutSec counts from the start of the run. The worker moves it along after every
    combination, so a big dataset or a slow laptop is fine and only a stuck run is stopped."""
    return math.ceil(run_seconds(job)) + STALL_SEC


# ---------------------------------------------------------------- queries
def _active_ds_ids(sub_id: int, latest: bool = False) -> list[int]:
    q = Dataset.query.filter_by(subID=sub_id, dsIsRetired=False).order_by(Dataset.dsID)
    if latest:  # a locking read sees other requests' commits, not this transaction's snapshot
        q = q.with_for_update(read=True)
    return [d.dsID for d in q]


def running_job() -> TuningJob | None:
    for job in TuningJob.query.filter_by(jobState="running").order_by(TuningJob.jobID).all():
        reap(job)
        if job.jobState == "running":
            return job
    return None


def pending_job(sub_id: int) -> TuningJob | None:
    return (TuningJob.query.filter_by(subID=sub_id, jobState="done")
            .order_by(TuningJob.jobID.desc()).first())


def active_xgb(sub_id: int) -> MlModel | None:
    return MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=True).first()


def latest_job(sub_id: int) -> TuningJob | None:
    return TuningJob.query.filter_by(subID=sub_id).order_by(TuningJob.jobID.desc()).first()


# ---------------------------------------------------------------- actions
def start_auto_tune(subject, user, test_size: float | None = None) -> TuningJob:
    """test_size None keeps the split of the subject's current model."""
    from ml.tune import tune_allowed
    busy = running_job()
    if busy is not None:
        raise TuningBusy(BUSY.format(code=db.session.get(Subject, busy.subID).subCode))
    ds_ids = _active_ds_ids(subject.subID)
    if not ds_ids:
        raise ValueError("Upload or harvest a dataset for this subject first.")
    coursework_only = subject.subAssessType == "C"
    test_size = test_size or current_test_size(subject, current_app.config["ARTIFACT_ROOT"])
    ok, why = tune_allowed(dataset_frame(ds_ids), subject.subNumSlots, coursework_only, test_size)
    if not ok:
        raise ValueError(why)
    discard_pending(subject.subID, None)
    level = get_level()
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
    except Exception as err:  # the process could not start: do not leave a "running" ghost
        job.jobState, job.jobError, job.jobEndedAt = "failed", f"Could not start Auto-tune: {err}"[:255], datetime.now()
        db.session.commit()
        raise
    audit(user.userID, "AUTO_TUNE_START", "tuning_job", job.jobID,
          {"subID": subject.subID, "level": level, "testSize": test_size, "datasets": ds_ids})
    db.session.commit()
    return job


def run_manual(subject, settings_raw: dict, user, note=steps.silent, test_size: float | None = None) -> TuningJob:
    from ml.params import validate_settings
    settings = validate_settings(settings_raw, with_rf=subject.subAssessType != "C")
    busy = running_job()
    if busy is not None and busy.subID == subject.subID:
        raise TuningBusy(BUSY.format(code=subject.subCode))
    ds_ids = _active_ds_ids(subject.subID)
    if not ds_ids:
        raise ValueError("Upload or harvest a dataset for this subject first.")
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
    # Claim the result with one conditional UPDATE: it sees the latest committed row and locks it,
    # so a discard or a second Apply from another tab cannot slip in between the check and the write.
    claimed = TuningJob.query.filter(
        TuningJob.jobID == job_id, TuningJob.subID == sub_id, TuningJob.jobState == "done",
        TuningJob.xgbModelID.isnot(None)).update({"jobState": "applied"}, synchronize_session=False)
    if claimed != 1:
        db.session.rollback()
        raise TuningConflict(STALE_MSG)
    db.session.expire_all()
    job = db.session.get(TuningJob, job_id)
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
    """Throw away the subject's waiting result. With note=DATASETS_CHANGED a
    running Auto-tune is also marked, so its result is discarded when it ends."""
    # Bulk UPDATEs act on the latest committed rows, so a job that finished a moment ago is caught.
    TuningJob.query.filter_by(subID=sub_id, jobState="done").update(
        {"jobState": "discarded", "jobNote": note}, synchronize_session=False)
    if note == DATASETS_CHANGED:
        TuningJob.query.filter_by(subID=sub_id, jobState="running").update(
            {"jobNote": note}, synchronize_session=False)
    db.session.commit()
    db.session.expire_all()


def reap(job: TuningJob) -> None:
    """Stop a running Auto-tune that has passed its time limit (see new_limit)."""
    if job.jobState != "running" or not job.jobTimeoutSec or job.jobStartedAt is None:
        return
    if run_seconds(job) <= job.jobTimeoutSec:
        return
    if _is_ours(job):  # never kill a program that has since been given the same PID
        kill_process(job.jobPid)
    job.jobState, job.jobError, job.jobEndedAt = "failed", TIMEOUT_MSG, datetime.now()
    audit(job.userID, "AUTO_TUNE_FAILED", "tuning_job", job.jobID, {"error": TIMEOUT_MSG})
    db.session.commit()
    steps.open_log(f"tune-{job.jobID}", fresh=False)(f"Stopped: {TIMEOUT_MSG}", bad=True)


def sweep_interrupted() -> int:
    """On start-up: running jobs whose process is gone become 'interrupted'."""
    n = 0
    for job in TuningJob.query.filter_by(jobState="running").all():
        if not _is_ours(job):
            job.jobState, job.jobError, job.jobEndedAt = "interrupted", INTERRUPTED_MSG, datetime.now()
            steps.open_log(f"tune-{job.jobID}", fresh=False)(f"Stopped: {INTERRUPTED_MSG}", bad=True)
            n += 1
    db.session.commit()
    return n


# ---------------------------------------------------------------- process control (Windows)
def launch_process(job_id: int) -> int:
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
    """The job's worker is still running: its PID is alive AND was started at the
    recorded time (Windows reuses PIDs, so a PID alone could be another program)."""
    if not job.jobPid or not pid_alive(job.jobPid):
        return False
    started = process_start_time(job.jobPid)
    return job.jobProcStart is None or started == job.jobProcStart


def process_start_time(pid: int) -> int | None:
    """Creation time of a process (FILETIME as int), or None if it is gone."""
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
    # Never os.kill(pid, 0) on Windows: signal 0 is CTRL_C_EVENT.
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
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
