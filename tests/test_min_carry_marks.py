# Training needs CM1 and CM2; prediction needs only CM1.
from datetime import datetime, timedelta
from decimal import Decimal as D

import numpy as np
import pytest

from app import tuning
from app.db_models import CarryMark, DatasetRecord, Subject, TuningJob, User, db
from app.demo import _synthetic_records
from app.services import harvest
from ml.params import DEFAULT_SETTINGS
from ml.train_subject import make_split, train
from ml.tune_job import run_job
from tests.conftest import make_frame, make_subject
from tests.test_final_max import _class_with_lecturer, _new_subject, _upload


def test_upload_without_cm2_column_is_refused(app, admin_client):
    # A training file without CM2 is refused.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    r = _upload(admin_client, sub_id, make_frame(n=40, slots=1))
    assert "cm1, cm2 and finalMark" in r.json["error"]


def test_upload_rejects_only_the_rows_with_a_blank_cm2(app, admin_client):
    # Only the rows with a blank CM2 are rejected.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    df = make_frame(n=40)
    df.loc[3, "CM2"] = np.nan
    r = _upload(admin_client, sub_id, df)
    assert (r.json["good"], r.json["bad"]) == (39, 1)
    assert r.json["reasons"] == ["Row 5: cm2 is required (training needs at least two carry marks)"]


def test_later_carry_marks_may_still_be_blank(app, admin_client):
    # CM3 and later may be blank.
    r = admin_client.post("/admin/api/subjects", json={"code": "S3", "name": "s", "numSlots": 3, "finalMax": 20})
    df = make_frame(n=40, slots=3)
    df.loc[0, "CM3"] = np.nan
    r = _upload(admin_client, r.json["subID"], df)
    assert (r.json["good"], r.json["bad"]) == (40, 0)


def test_training_skips_records_without_cm2():
    # Training leaves out records without CM2.
    df = make_frame(slots=3)
    df.loc[:9, ["CM2", "CM3"]] = np.nan
    said = []
    _, _, meta, _ = train(df, 3, {"xgb": DEFAULT_SETTINGS["xgb"]}, with_baseline=False, note=said.append)
    assert meta["n_rows_total"] == len(df) - 10 == meta["n_rows_train"] + meta["n_rows_test"]
    assert any("10 records" in s for s in said)


def test_training_refuses_a_single_carry_mark():
    # Training with only CM1 is refused.
    with pytest.raises(ValueError, match="at least two carry marks"):
        make_split(make_frame(slots=1), 2)


def test_harvest_needs_two_carry_marks(app, admin_client):
    # A student is harvested only with CM1 and CM2.
    sub_id = _new_subject(admin_client)["subID"]
    _lect, _off, e = _class_with_lecturer(app, sub_id)
    ready = lambda: next(s for s in admin_client.get("/admin/api/subjects").json if s["subID"] == sub_id)["readyToHarvest"]
    e.carry_marks.append(CarryMark(userID=e.userID, offerID=e.offerID, cmSlot=1, cmMark=D("15")))
    e.enrFinalMark, e.enrStatus = D("74"), "C"
    db.session.commit()
    assert ready() == 0 and harvest(sub_id, admin_client.admin_id) is None
    e.carry_marks.append(CarryMark(userID=e.userID, offerID=e.offerID, cmSlot=2, cmMark=D("14")))
    db.session.commit()
    assert ready() == 1
    ds = harvest(sub_id, admin_client.admin_id)
    assert DatasetRecord.query.filter_by(dsID=ds.dsID).one().recCm2 == D("14.00")


def test_new_subject_needs_two_carry_marks(app, admin_client):
    # A new subject needs at least two carry marks.
    r = admin_client.post("/admin/api/subjects", json={"code": "ONE", "name": "One", "numSlots": 1})
    assert r.status_code == 400 and "2 to 5" in r.json["error"]


def test_old_one_mark_subject_can_still_be_renamed(app, admin_client):
    # An old one-mark subject can still be edited.
    sub = Subject(subCode="OLD", subName="Old", subNumSlots=1)
    db.session.add(sub)
    db.session.commit()
    r = admin_client.patch(f"/admin/api/subjects/{sub.subID}", json={"code": "OLD", "name": "New", "numSlots": 1})
    assert r.status_code == 200, r.json


def test_every_demo_record_can_be_trained_on():
    # Every demo record has CM2.
    assert all(r["cms"][1] is not None for n in (2, 3, 4) for r in _synthetic_records(n, 320, 7))


# Auto-tune time limit
def _job(admin_client):
    # Start an Auto-tune run.
    sub = db.session.get(Subject, make_subject(admin_client))
    return tuning.start_auto_tune(sub, db.session.get(User, admin_client.admin_id))


def test_slow_run_that_keeps_going_is_not_stopped(app, admin_client):
    # A slow run is stopped only when nothing finishes for too long.
    job = _job(admin_client)
    job.jobStartedAt = datetime.now() - timedelta(hours=3)
    job.jobTimeoutSec = tuning.new_limit(job)       # what the worker saves after each combination
    db.session.commit()
    assert tuning.running_job() is job
    job.jobStartedAt -= timedelta(seconds=tuning.STALL_SEC + 5)   # then nothing finishes for too long
    db.session.commit()
    assert tuning.running_job() is None and job.jobState == "failed"


def test_worker_moves_the_limit_after_each_combination(app, admin_client):
    # The time limit is extended after each combination.
    job = _job(admin_client)
    job_id = job.jobID
    job.jobStartedAt = datetime.now() - timedelta(hours=3)
    db.session.commit()
    run_job(job_id, n_per_model=1)
    assert db.session.get(TuningJob, job_id).jobTimeoutSec >= 3 * 3600 + tuning.STALL_SEC


def test_time_left_follows_this_runs_own_speed(app, admin_client):
    # The time left is based on this run's speed.
    job = _job(admin_client)
    job.jobStartedAt, job.jobProgressDone = datetime.now() - timedelta(seconds=600), 10
    db.session.commit()
    assert 2280 <= tuning.seconds_left(job) <= 2300      # 38 left at 60 seconds each


def test_estimate_prefers_the_subjects_own_runs(app, admin_client):
    # The estimate uses the subject's own past runs first.
    job = _job(admin_client)
    job.jobState, job.jobSecPerCandidate = "applied", 30
    db.session.commit()
    other = db.session.get(Subject, make_subject(admin_client, code="MAT101"))
    db.session.add(TuningJob(subID=other.subID, jobKind="A", jobState="applied", jobSecPerCandidate=10,
                             jobDatasetIDs=[1], userID=admin_client.admin_id))
    db.session.commit()
    assert tuning.sec_per_candidate(job.subID) == 30 and tuning.sec_per_candidate(other.subID) == 10
    assert tuning.sec_per_candidate() == 20
