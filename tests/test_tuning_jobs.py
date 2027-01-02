# Tests for starting, applying, discarding and timing out a run.
from datetime import datetime, timedelta

import pandas as pd
import pytest

from app import tuning
from app.db_models import AuditLog, MlModel, Subject, TuningJob, User, db
from app.services import current_settings, train_subject_model
from ml.params import DEFAULT_SETTINGS, validate_settings
from ml.tune_job import run_job
from tests.conftest import make_frame, make_subject


def _ctx(admin_client, code="POR101", **kw):
    # Create a subject and get the admin.
    sub = db.session.get(Subject, make_subject(admin_client, code=code, **kw))
    return sub, db.session.get(User, admin_client.admin_id)


def _manual(sub, user, **xgb):
    # Train once with changed XGBoost settings.
    s = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    s["xgb"].update(xgb)
    return tuning.run_manual(sub, s, user)


def test_start_records_job_and_launches(app, admin_client):
    # Starting a run records it and launches the worker.
    sub, user = _ctx(admin_client)
    job = tuning.start_auto_tune(sub, user)
    assert job.jobState == "running" and job.jobProgressTotal == 48 and job.jobLevel == "standard"
    assert app.launched == [(job.jobID,)] and job.jobPid == 999999
    assert AuditLog.query.filter_by(logAction="AUTO_TUNE_START").count() == 1


def test_second_start_anywhere_is_busy(app, admin_client):
    # Only one run at a time in the whole system.
    por, user = _ctx(admin_client)
    mat, _ = _ctx(admin_client, code="MAT101")
    tuning.start_auto_tune(por, user)
    with pytest.raises(tuning.TuningBusy, match="already running for POR101"):
        tuning.start_auto_tune(mat, user)


def test_level_quick_sets_total_and_timeout(app, admin_client):
    # The Quick level tries fewer combinations.
    sub, user = _ctx(admin_client)
    tuning.set_level("quick", user)
    job = tuning.start_auto_tune(sub, user)
    assert job.jobProgressTotal == 16 and job.jobTimeoutSec == tuning.STALL_SEC
    assert AuditLog.query.filter_by(logAction="SETTING_CHANGE").count() == 1
    with pytest.raises(ValueError):
        tuning.set_level("huge", user)


def test_worker_run_job_completes(app, admin_client):
    # A finished run saves its models but doesn't use them yet.
    sub, user = _ctx(admin_client)
    job_id = tuning.start_auto_tune(sub, user).jobID
    run_job(job_id, n_per_model=2)
    job = db.session.get(TuningJob, job_id)
    assert job.jobState == "done" and (job.jobProgressDone, job.jobProgressTotal) == (4, 4)
    assert validate_settings(job.jobSettings, with_rf=True) == job.jobSettings
    assert float(job.jobSecPerCandidate) > 0
    x, r = db.session.get(MlModel, job.xgbModelID), db.session.get(MlModel, job.rfModelID)
    assert not x.modelIsActive and not r.modelIsActive and x.modelParams == job.jobSettings["xgb"]
    assert tuning.pending_job(sub.subID).jobID == job_id


def test_manual_run_and_apply(app, admin_client):
    # Applying a result replaces the model in use.
    sub, user = _ctx(admin_client)
    first = _manual(sub, user)
    tuning.apply(first.jobID, sub.subID, user)
    job = _manual(sub, user, max_depth=5)
    assert job.jobKind == "M" and job.jobState == "done"
    model = tuning.apply(job.jobID, sub.subID, user)
    assert model.modelIsActive and db.session.get(MlModel, first.xgbModelID).modelIsActive is False
    assert db.session.get(TuningJob, job.jobID).jobState == "applied"


def test_new_manual_run_discards_previous_pending(app, admin_client):
    # A new result replaces the one waiting.
    sub, user = _ctx(admin_client)
    a = _manual(sub, user)
    _manual(sub, user, max_depth=4)
    assert db.session.get(TuningJob, a.jobID).jobState == "discarded"


def test_apply_stale_job_conflicts(app, admin_client):
    # A result can't be applied twice.
    sub, user = _ctx(admin_client)
    job = _manual(sub, user)
    tuning.apply(job.jobID, sub.subID, user)
    with pytest.raises(tuning.TuningConflict):
        tuning.apply(job.jobID, sub.subID, user)


def test_retrain_uses_current_settings(app, admin_client):
    # Retraining keeps the settings in use.
    sub, user = _ctx(admin_client)
    tuning.apply(_manual(sub, user, max_depth=5).jobID, sub.subID, user)
    assert current_settings(sub)["xgb"]["max_depth"] == 5
    _s, _m, _mt, x, _r = train_subject_model(sub, tuning._active_ds_ids(sub.subID), app.config["ARTIFACT_ROOT"])
    assert x.modelParams["max_depth"] == 5 and x.modelIsActive


def test_timeout_reaps_and_kills(app, admin_client, monkeypatch):
    # A run past its time limit is ended.
    killed = []
    monkeypatch.setattr(tuning, "kill_process", killed.append)
    monkeypatch.setattr(tuning, "pid_alive", lambda pid: True)          # the worker is still there
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 111)  # and it is the same process
    sub, user = _ctx(admin_client)
    job = tuning.start_auto_tune(sub, user)
    job.jobStartedAt = datetime.now() - timedelta(hours=1)
    db.session.commit()
    assert tuning.running_job() is None and killed == [999999]
    assert job.jobState == "failed" and job.jobError == tuning.TIMEOUT_MSG


def test_sweep_marks_dead_running_jobs_interrupted(app, admin_client, monkeypatch):
    # A run that died is marked interrupted at start-up.
    monkeypatch.setattr(tuning, "pid_alive", lambda pid: False)
    sub, user = _ctx(admin_client)
    job = tuning.start_auto_tune(sub, user)
    assert tuning.sweep_interrupted() == 1
    assert job.jobState == "interrupted" and job.jobError == tuning.INTERRUPTED_MSG
    assert tuning.start_auto_tune(sub, user).jobState == "running"


def test_pid_alive_on_this_process_and_a_dead_pid():
    # Tells a running process from a dead one.
    import os
    assert tuning.pid_alive(os.getpid()) is True
    assert tuning.pid_alive(4_000_000) is False


def test_tune_refused_for_tiny_tier(app, admin_client):
    # Auto-tune is refused when a tier has too few students.
    df = make_frame()
    df = pd.concat([df[df.final_mark >= 15].head(5), df[df.final_mark < 15]])
    sub, user = _ctx(admin_client, frame=df)
    with pytest.raises(ValueError, match="On Track"):
        tuning.start_auto_tune(sub, user)


def test_timeout_does_not_kill_a_reused_pid(app, admin_client, monkeypatch):
    # A timeout never ends another program that got the same process number.
    killed = []
    monkeypatch.setattr(tuning, "kill_process", killed.append)
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 111)   # at launch
    sub, user = _ctx(admin_client)
    job = tuning.start_auto_tune(sub, user)
    assert job.jobProcStart == 111
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 222)   # PID now belongs to another program
    job.jobStartedAt = datetime.now() - timedelta(hours=1)
    db.session.commit()
    assert tuning.running_job() is None and killed == [] and job.jobState == "failed"


def test_sweep_treats_reused_pid_as_dead(app, admin_client, monkeypatch):
    # A reused process number counts as a dead run.
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 111)
    sub, user = _ctx(admin_client)
    job = tuning.start_auto_tune(sub, user)
    monkeypatch.setattr(tuning, "pid_alive", lambda pid: True)
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 222)
    assert tuning.sweep_interrupted() == 1 and job.jobState == "interrupted"


def test_process_start_time_of_this_process_is_stable():
    # A process keeps the same start time.
    import os
    a, b = tuning.process_start_time(os.getpid()), tuning.process_start_time(os.getpid())
    assert a and a == b and tuning.process_start_time(4_000_000) is None


# races between the worker and web requests
from sqlalchemy import text  # noqa: E402

from app import services  # noqa: E402


def _elsewhere(sql, **params):
    # Change the database as if from another request.
    with db.engine.begin() as conn:
        conn.execute(text(sql), params)


def test_dataset_change_while_worker_registers_discards_result(app, admin_client, monkeypatch):
    # A result is discarded if the datasets change while it is saved.
    sub, user = _ctx(admin_client)
    job_id = tuning.start_auto_tune(sub, user).jobID
    real = services.register_search_result

    def slow_register(*a, **kw):  # an upload lands while the artifacts are being saved
        # Save the result, but the datasets change meanwhile.
        out = real(*a, **kw)
        _elsewhere("UPDATE tuning_job SET jobNote='datasets_changed' WHERE jobID=:j", j=job_id)
        return out
    monkeypatch.setattr(services, "register_search_result", slow_register)
    run_job(job_id, n_per_model=2)
    db.session.rollback()
    job = db.session.get(TuningJob, job_id)
    assert job.jobState == "discarded"
    assert AuditLog.query.filter_by(logAction="AUTO_TUNE_DONE").count() == 0


def test_apply_after_discard_by_another_request_conflicts(app, admin_client):
    # A result discarded by another request can't be applied.
    sub, user = _ctx(admin_client)
    active = lambda: [m.modelID for m in MlModel.query.filter_by(subID=sub.subID, modelAlgorithm="X", modelIsActive=True)]
    active_before = active()
    job = _manual(sub, user, max_depth=3)
    assert job.jobState == "done"  # this request has seen it waiting
    _elsewhere("UPDATE tuning_job SET jobState='discarded' WHERE jobID=:j", j=job.jobID)  # ...another discards it
    with pytest.raises(tuning.TuningConflict):
        tuning.apply(job.jobID, sub.subID, user)
    db.session.rollback()
    assert active() == active_before
    assert db.session.get(TuningJob, job.jobID).jobState == "discarded"


def test_manual_train_discarded_when_datasets_change_during_training(app, admin_client, monkeypatch):
    # A manual result is discarded if the datasets change during training.
    sub, user = _ctx(admin_client)
    real = tuning.train_subject_model

    def train_then_retire(subject, *a, **kw):
        # Train, but the dataset is retired meanwhile.
        out = real(subject, *a, **kw)
        _elsewhere("UPDATE dataset SET dsIsRetired=1 WHERE subID=:s", s=subject.subID)
        return out
    monkeypatch.setattr(tuning, "train_subject_model", train_then_retire)
    with pytest.raises(tuning.TuningConflict, match="datasets changed"):
        _manual(sub, user, max_depth=3)
    db.session.rollback()
    assert TuningJob.query.filter_by(jobState="done").count() == 0
