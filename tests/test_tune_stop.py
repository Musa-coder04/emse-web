# Tests for the Stop button of a running Auto-tune.
import pytest

from app import tuning
from app.db_models import AuditLog, MlModel, TuningJob, User, db
from ml.tune_job import run_job
from tests.conftest import make_subject


@pytest.fixture
def killed(monkeypatch):
    # Pretend the worker is alive and record what gets ended.
    pids = []
    monkeypatch.setattr(tuning, "kill_process", pids.append)
    monkeypatch.setattr(tuning, "pid_alive", lambda pid: True)
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 111)
    return pids


def _start(client, sub_id):
    # Start Auto-tune.
    return client.post(f"/admin/api/subjects/{sub_id}/auto-tune").json["jobID"]


def _stop(client, sub_id, job_id):
    # Press Stop.
    return client.post(f"/admin/api/subjects/{sub_id}/auto-tune/stop", json={"jobID": job_id})


def test_stop_ends_the_run_and_allows_a_new_one(admin_client, killed):
    # Stop ends the run, and a new one can start.
    sub_id = make_subject(admin_client)
    job_id = _start(admin_client, sub_id)
    assert _stop(admin_client, sub_id, job_id).status_code == 200
    job = db.session.get(TuningJob, job_id)
    assert killed == [999999] and job.jobState == "interrupted" and job.jobEndedAt is not None
    st = admin_client.get(f"/admin/api/subjects/{sub_id}/tuning").json
    assert st["running"] is None and st["pending"] is None and st["lastNote"] == tuning.STOPPED_MSG
    assert AuditLog.query.filter_by(logAction="AUTO_TUNE_STOPPED").count() == 1
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/auto-tune").status_code == 202


def test_stop_never_ends_another_process(admin_client, killed, monkeypatch):
    # Stop never ends another program that got the same process number.
    sub_id = make_subject(admin_client)
    job_id = _start(admin_client, sub_id)
    monkeypatch.setattr(tuning, "process_start_time", lambda pid: 222)   # Windows reused the number
    assert _stop(admin_client, sub_id, job_id).status_code == 200
    assert killed == [] and db.session.get(TuningJob, job_id).jobState == "interrupted"


def test_stop_refuses_a_finished_or_wrong_run(admin_client, killed):
    # Stop is refused for a finished run or another subject's run.
    a, b = make_subject(admin_client), make_subject(admin_client, code="MAT101")
    job_id = _start(admin_client, a)
    assert _stop(admin_client, b, job_id).status_code == 409        # another subject's run
    assert _stop(admin_client, a, None).status_code == 400
    assert db.session.get(TuningJob, job_id).jobState == "running"
    TuningJob.query.filter_by(jobID=job_id).update({"jobState": "done"})
    db.session.commit()
    assert _stop(admin_client, a, job_id).status_code == 409
    db.session.expire_all()
    assert killed == [] and db.session.get(TuningJob, job_id).jobState == "done"   # result is kept


def test_worker_that_outlives_the_stop_saves_nothing(admin_client, killed):
    # A stopped run saves no model.
    sub_id = make_subject(admin_client)
    job_id = _start(admin_client, sub_id)
    _stop(admin_client, sub_id, job_id)
    run_job(job_id, n_per_model=1)
    db.session.expire_all()
    assert db.session.get(TuningJob, job_id).jobState == "interrupted" and MlModel.query.count() == 0


def test_only_an_admin_can_stop(app):
    # Lecturers can't stop a run.
    lect = User(userEmail="l@test.local", userFullName="L", userPasswordHash="x",
                userMustChangePassword=False, userRole="L")
    db.session.add(lect)
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as s:
        s["uid"] = lect.userID
    assert _stop(client, 1, 1).status_code == 403
