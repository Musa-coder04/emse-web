# Tests for the 80/20 and 70/30 split.
import pytest

from app import tuning
from app.db_models import MlModel, Subject, TuningJob, User, db
from app.routes.admin import _meta_for
from ml import tune_job
from ml.params import DEFAULT_SETTINGS, clean_test_size, split_text
from ml.train_subject import make_split
from tests.conftest import make_frame, make_subject


def _url(sub_id, what):
    # Address of a subject action.
    return f"/admin/api/subjects/{sub_id}/{what}"


def test_values():
    # Only 80/20 and 70/30 are accepted.
    assert clean_test_size(None) is None and clean_test_size(0.3) == 0.3
    assert (split_text(0.2), split_text(0.3)) == ("80/20", "70/30")
    for bad in (0, 0.5, 1, -0.2, "0.3", True, [0.2]):
        with pytest.raises(ValueError):
            clean_test_size(bad)


def test_share_of_test_records():
    # The right number of records is set aside for testing.
    df = make_frame(200)
    assert len(make_split(df, 2, test_size=0.2).X_te) == 40
    assert len(make_split(df, 2, test_size=0.3).X_te) == 60


def test_retrain_uses_and_keeps_the_split(app, admin_client):
    # Retraining remembers the last split.
    sub_id = make_subject(admin_client)
    assert admin_client.get(_url(sub_id, "models")).json["testSize"] == 0.2
    assert admin_client.post(_url(sub_id, "train"), json={"testSize": 0.3}).status_code == 200
    got = admin_client.get(_url(sub_id, "models")).json
    assert got["testSize"] == 0.3 and got["active"]["checkpoints"]["CM1"]["n_rows"] == 60
    assert admin_client.post(_url(sub_id, "train"), json={}).status_code == 200   # not given: keep 70/30
    assert admin_client.get(_url(sub_id, "models")).json["testSize"] == 0.3


def test_manual_run_reports_a_different_split(app, admin_client):
    # The page is told when two results used different splits.
    sub_id = make_subject(admin_client)
    admin_client.post(_url(sub_id, "train"), json={"testSize": 0.2})
    p = admin_client.post(_url(sub_id, "train-manual"), json={"settings": DEFAULT_SETTINGS, "testSize": 0.3}).json["pending"]
    assert p["testSize"] == 0.3 and p["differentSplit"] is True and p["differentData"] is False
    p = admin_client.post(_url(sub_id, "train-manual"), json={"settings": DEFAULT_SETTINGS, "testSize": 0.2}).json["pending"]
    assert p["differentSplit"] is False


def test_auto_tune_passes_the_split_to_its_process(app, admin_client):
    # Auto-tune uses the split the admin chose.
    sub_id = make_subject(admin_client)
    r = admin_client.post(_url(sub_id, "auto-tune"), json={"testSize": 0.3})
    assert r.status_code == 202
    tune_job.run_job(r.json["jobID"], n_per_model=1)
    db.session.expire_all()
    job = db.session.get(TuningJob, r.json["jobID"])
    assert job.jobState == "done" and set(job.jobSettings) == {"xgb", "rf"}
    assert _meta_for(db.session.get(MlModel, job.xgbModelID))["test_size"] == 0.3


def test_auto_tune_defaults_to_the_current_split(app, admin_client):
    # Auto-tune uses the current split if none is chosen.
    sub_id = make_subject(admin_client)
    job = tuning.start_auto_tune(db.session.get(Subject, sub_id), db.session.get(User, admin_client.admin_id))
    assert job.jobSettings == {"testSize": 0.2}


@pytest.mark.parametrize("what", ["train", "train-manual", "auto-tune"])
def test_other_splits_are_refused(app, admin_client, what):
    # Any other split is refused and nothing is trained.
    sub_id = make_subject(admin_client)
    r = admin_client.post(_url(sub_id, what), json={"testSize": 0.5, "settings": DEFAULT_SETTINGS})
    assert r.status_code == 422 and "80/20 or 70/30" in r.json["error"]
    assert MlModel.query.count() == 0
