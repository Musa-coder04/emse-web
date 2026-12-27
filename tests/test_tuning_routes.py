import pytest

from app import tuning
from app.db_models import AuditLog, Dataset, TuningJob, User, db
from ml.params import DEFAULT_SETTINGS
from ml.tune_job import run_job
from tests.conftest import make_subject


def _settings(**xgb):
    s = {k: dict(v) for k, v in DEFAULT_SETTINGS.items()}
    s["xgb"].update(xgb)
    return s


def _status(client, sub_id):
    r = client.get(f"/admin/api/subjects/{sub_id}/tuning")
    assert r.status_code == 200, r.json
    return r.json


def _manual(client, sub_id, **xgb):
    return client.post(f"/admin/api/subjects/{sub_id}/train-manual", json={"settings": _settings(**xgb)})


def _ds_id(sub_id):
    return Dataset.query.filter_by(subID=sub_id).first().dsID


def test_tuning_status_defaults(admin_client):
    st = _status(admin_client, make_subject(admin_client))
    assert st["current"] == DEFAULT_SETTINGS and st["level"] == "standard" and st["withRf"] is True
    assert st["autoAllowed"] is True and st["pending"] is None and st["running"] is None
    assert st["ranges"]["xgb"]["learning_rate"] == [0.001, 1.0, False]


def test_auto_tune_starts_then_busy_is_409(app, admin_client):
    a = make_subject(admin_client)
    b = make_subject(admin_client, code="MAT101")
    assert admin_client.post(f"/admin/api/subjects/{a}/auto-tune").status_code == 202
    r = admin_client.post(f"/admin/api/subjects/{b}/auto-tune")
    assert r.status_code == 409 and "already running for POR101" in r.json["error"]
    assert _status(admin_client, b)["running"]["subCode"] == "POR101"
    assert _status(admin_client, b)["running"]["leftSec"] > 0


def test_train_manual_rejects_bad_value(admin_client):
    sub_id = make_subject(admin_client)
    r = _manual(admin_client, sub_id, learning_rate="abc")
    assert r.status_code == 422 and "Learning rate" in r.json["error"]


def test_train_manual_then_apply(admin_client):
    sub_id = make_subject(admin_client)
    r = _manual(admin_client, sub_id, max_depth=4)
    assert r.status_code == 200
    p = r.json["pending"]
    assert p["kind"] == "M" and p["settings"]["xgb"]["max_depth"] == 4
    assert set(p["new"]["xgb"]) == {"CM1", "CM2"} == set(p["new"]["rf"]) and p["current"]["xgb"] == {}
    r = admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": p["jobID"]})
    assert r.status_code == 200
    m = admin_client.get(f"/admin/api/subjects/{sub_id}/models").json
    assert m["active"]["version"] == r.json["version"] and m["baseline"]["masked"] is True
    assert _status(admin_client, sub_id)["current"]["xgb"]["max_depth"] == 4


def test_apply_stale_job_conflicts(admin_client):
    sub_id = make_subject(admin_client)
    job_id = _manual(admin_client, sub_id).json["pending"]["jobID"]
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": job_id}).status_code == 200
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": job_id}).status_code == 409


def test_dataset_change_discards_pending(admin_client):
    sub_id = make_subject(admin_client)
    _manual(admin_client, sub_id)
    r = admin_client.post(f"/admin/api/datasets/{_ds_id(sub_id)}/retire", json={"retired": True})
    assert r.status_code == 200
    st = _status(admin_client, sub_id)
    assert st["pending"] is None and st["lastNote"] == tuning.DISCARD_MSG


def test_job_finishing_after_dataset_change_is_discarded(app, admin_client):
    sub_id = make_subject(admin_client)
    job_id = admin_client.post(f"/admin/api/subjects/{sub_id}/auto-tune").json["jobID"]
    admin_client.post("/admin/api/datasets", json={})  # no-op guard: unrelated bad request must not discard
    make_subject(admin_client, code="MAT101")          # another subject's upload must not discard either
    assert db.session.get(TuningJob, job_id).jobNote is None
    admin_client.post(f"/admin/api/datasets/{_ds_id(sub_id)}/retire", json={"retired": True})
    run_job(job_id, n_per_model=2)
    assert db.session.get(TuningJob, job_id).jobState == "discarded"
    assert _status(admin_client, sub_id)["pending"] is None


def test_retrain_discards_pending_and_keeps_settings(admin_client):
    sub_id = make_subject(admin_client)
    job_id = _manual(admin_client, sub_id, max_depth=5).json["pending"]["jobID"]
    admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": job_id})
    _manual(admin_client, sub_id, max_depth=3)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train").status_code == 200
    st = _status(admin_client, sub_id)
    assert st["pending"] is None and st["lastNote"] is None and st["current"]["xgb"]["max_depth"] == 5


def test_level_put_audited_and_validated(admin_client):
    assert admin_client.get("/admin/api/settings/auto-tune-level").json["level"] == "standard"
    r = admin_client.put("/admin/api/settings/auto-tune-level", json={"level": "thorough"})
    assert r.status_code == 200 and r.json["level"] == "thorough"
    assert AuditLog.query.filter_by(logAction="SETTING_CHANGE").count() == 1
    assert admin_client.put("/admin/api/settings/auto-tune-level", json={"level": "huge"}).status_code == 422


def test_coursework_only_has_no_rf(admin_client):
    st = _status(admin_client, make_subject(admin_client, assess="C"))
    assert st["withRf"] is False and "rf" not in st["current"]


@pytest.mark.parametrize("method,path", [
    ("get", "/admin/api/subjects/1/tuning"), ("post", "/admin/api/subjects/1/auto-tune"),
    ("post", "/admin/api/subjects/1/train-manual"), ("post", "/admin/api/subjects/1/apply"),
    ("get", "/admin/api/settings/auto-tune-level"), ("put", "/admin/api/settings/auto-tune-level")])
def test_non_admin_forbidden(app, method, path):
    lect = User(userEmail="l@test.local", userFullName="L", userPasswordHash="x",
                userMustChangePassword=False, userRole="L")
    db.session.add(lect)
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as s:
        s["uid"] = lect.userID
    assert getattr(client, method)(path, json={}).status_code == 403


def test_train_manual_datasets_changed_is_409(app, admin_client, monkeypatch):
    from app import tuning
    sub_id = make_subject(admin_client)
    def boom(*a, **kw):
        raise tuning.TuningConflict(tuning.DISCARD_MSG)
    monkeypatch.setattr(tuning, "run_manual", boom)
    r = admin_client.post(f"/admin/api/subjects/{sub_id}/train-manual", json={"settings": {}})
    assert r.status_code == 409 and r.get_json()["error"] == "Results discarded: the datasets changed."


# ---- dataset lock: only models that were put into use freeze a dataset -------------
from pathlib import Path  # noqa: E402

from app.db_models import MlModel  # noqa: E402
from tests.conftest import frame_to_csv, make_frame  # noqa: E402


def _ds_id(sub_id):
    return Dataset.query.filter_by(subID=sub_id).order_by(Dataset.dsID.desc()).first().dsID


def _try_manual(admin_client, sub_id):
    r = admin_client.post(f"/admin/api/subjects/{sub_id}/train-manual", json={"settings": DEFAULT_SETTINGS})
    assert r.status_code == 200, r.json
    return r.json["pending"]["jobID"]


def test_trial_model_does_not_freeze_dataset(app, admin_client):
    sub_id = make_subject(admin_client)
    job_id = _try_manual(admin_client, sub_id)
    ds_id = _ds_id(sub_id)
    trial = MlModel.query.filter_by(subID=sub_id).all()
    folder = Path(app.config["ARTIFACT_ROOT"]) / Path(trial[0].modelArtifactPath).parent
    listed = {d["id"]: d for d in admin_client.get("/admin/api/datasets").json}
    assert listed[ds_id]["usedByModel"] is False
    assert listed[ds_id]["trialModels"] is True
    r = admin_client.delete(f"/admin/api/datasets/{ds_id}")
    assert r.status_code == 200, r.json
    assert MlModel.query.filter_by(subID=sub_id).count() == 0      # trial models go with the data
    job = db.session.get(TuningJob, job_id)
    assert job.jobState == "discarded" and job.xgbModelID is None and job.rfModelID is None
    assert folder.is_dir() and not any(folder.glob("*.json"))      # files gone, version number kept
    assert AuditLog.query.filter_by(logAction="DELETE_DATASET").count() == 1


def test_trial_version_number_is_not_reused(app, admin_client):
    sub_id = make_subject(admin_client)
    _try_manual(admin_client, sub_id)
    admin_client.delete(f"/admin/api/datasets/{_ds_id(sub_id)}")
    r = admin_client.post("/admin/api/datasets", json={"subID": sub_id, "fileName": "again.csv",
                                                       "text": frame_to_csv(make_frame(seed=7)), "commit": True})
    assert r.status_code == 200, r.json
    _try_manual(admin_client, sub_id)
    assert [m.modelVersion for m in MlModel.query.filter_by(subID=sub_id)] == [2, 2]


def test_applied_model_freezes_dataset(app, admin_client):
    sub_id = make_subject(admin_client)
    job_id = _try_manual(admin_client, sub_id)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": job_id}).status_code == 200
    assert admin_client.delete(f"/admin/api/datasets/{_ds_id(sub_id)}").status_code == 409


def test_retrained_model_freezes_dataset(app, admin_client):
    sub_id = make_subject(admin_client)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train").status_code == 200
    assert admin_client.delete(f"/admin/api/datasets/{_ds_id(sub_id)}").status_code == 409


def test_new_dataset_with_only_a_trial_is_deletable_while_old_stays_frozen(app, admin_client):
    sub_id = make_subject(admin_client)
    old = _ds_id(sub_id)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train").status_code == 200   # in use: old locked
    r = admin_client.post("/admin/api/datasets", json={"subID": sub_id, "fileName": "new.csv",
                                                       "text": frame_to_csv(make_frame(seed=3)), "commit": True})
    new = r.json["dsID"]
    _try_manual(admin_client, sub_id)                                                   # trial on old + new
    assert admin_client.delete(f"/admin/api/datasets/{new}").status_code == 200
    assert admin_client.delete(f"/admin/api/datasets/{old}").status_code == 409
    assert MlModel.query.filter_by(subID=sub_id, modelIsActive=True).count() >= 1       # active model untouched
