# Tests for the process log.
import os
import time

import pytest

from app import steps, tuning
from app.db_models import Subject, User, db
from ml.tune_job import run_job
from tests.conftest import make_subject

KEY = "run-" + "a" * 32
HEADER = "email;fullName;role;studNo;lectNo\n"


def _texts(key=KEY):
    # The text lines of a log.
    return [x["text"] for x in steps.read(key) if x["text"]]


def _import(client, text, **extra):
    # Import accounts with a log.
    return client.post("/admin/api/users/import", json={"text": text, "commit": True, "steps": KEY, **extra})


def test_import_log_counts_up_without_personal_data(app, admin_client):
    # The import log shows progress but no names, emails or IDs.
    r = _import(admin_client, HEADER + "".join(f"mail{i}@x.test;Secret Name;S;NO77{i};\n" for i in range(3)) + "bad;x;S;1;\n")
    assert r.json["committed"] == 3
    got = _texts()
    assert got[0] == "File checked: 3 new, 1 rejected" and got[-1] == "Done: 3 accounts saved"
    assert "3 of 3 passwords secured" in got
    pcts = [x["pct"] for x in steps.read(KEY) if x["pct"] is not None]
    assert pcts == sorted(pcts) and pcts[0] == 0 and pcts[-1] == 100
    raw = (app.config["STEP_LOG_DIR"] / f"{KEY}.jsonl").read_text()
    assert not any(s in raw for s in ("mail", "Secret", "NO77"))


def test_failed_import_log_hides_the_error_text(app, admin_client, monkeypatch):
    # A failed import hides the error details and saves nothing.
    def boom(*a, **k):
        # Fail on purpose.
        raise ValueError("duplicate mail0@x.test")
    monkeypatch.setattr("app.routes.admin.audit", boom)
    with pytest.raises(ValueError):
        _import(admin_client, HEADER + "mail0@x.test;N;S;N1;\n")
    last = steps.read(KEY)[-1]
    assert last["bad"] and last["text"] == "Stopped by an unexpected error."
    db.session.rollback()
    assert User.query.filter_by(userRole="S").count() == 0


def test_steps_endpoint(app, admin_client):
    # The page can read new log lines, but only when signed in.
    _import(admin_client, HEADER + "a@x.test;N;S;N1;\n")
    url = f"/admin/api/steps/{KEY}"
    every = admin_client.get(url).json
    assert every["found"] and admin_client.get(f"{url}?after=2").json["lines"] == every["lines"][2:]
    assert admin_client.get("/admin/api/steps/run-" + "b" * 32).json == {"found": False, "lines": []}
    assert admin_client.get("/admin/api/steps/..%5C..%5Cconfig").json["found"] is False
    assert app.test_client().get(url).status_code == 401


def test_import_works_without_or_with_a_bad_key(app, admin_client):
    # A missing or unsafe log name doesn't stop the import.
    assert _import(admin_client, HEADER + "a@x.test;N;S;N1;\n", steps=None).json["committed"] == 1
    assert _import(admin_client, HEADER + "b@x.test;N;S;N2;\n", steps="../../x").json["committed"] == 1
    assert not app.config["STEP_LOG_DIR"].exists()


def test_half_written_line_waits_and_old_logs_are_removed(app):
    # Unfinished lines are not shown and old logs are deleted.
    steps.open_log(KEY)("one")
    path = app.config["STEP_LOG_DIR"] / f"{KEY}.jsonl"
    with open(path, "ab") as f:
        f.write(b'{"t": "10:')
    assert [x["text"] for x in steps.read(KEY)] == ["one"]
    os.utime(path, (time.time() - 8 * 86400,) * 2)
    steps.open_log("run-" + "c" * 32)
    assert steps.read(KEY) is None


def test_retrain_log(app, admin_client):
    # Retraining logs each step.
    sub_id = make_subject(admin_client)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train", json={"steps": KEY}).status_code == 200
    got = _texts()
    assert got[0] == "Loaded 200 past student records from 1 dataset"
    assert got[1] == "Split 80/20: learning from 160 records, testing on the other 40"
    assert any(t.startswith("XGBoost at CM1: ") for t in got) and got[-1] == "Version 1 is now in use"


def test_coursework_only_log_leaves_out_the_misleading_last_score(app, admin_client):
    # The last checkpoint is left out for coursework-only subjects.
    sub_id = make_subject(admin_client, assess="C")
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train", json={"steps": KEY}).status_code == 200
    got = " | ".join(_texts())
    assert "XGBoost at CM1" in got and "at CM2" not in got and "Random Forest" not in got


def test_failed_manual_training_says_why(app, admin_client):
    # A failed training says why.
    sub_id = make_subject(admin_client)
    r = admin_client.post(f"/admin/api/subjects/{sub_id}/train-manual", json={"settings": {}, "steps": KEY})
    assert r.status_code == 422
    assert steps.read(KEY)[-1]["bad"] and r.json["error"] in _texts()[-1]


def test_auto_tune_log(app, admin_client):
    # Auto-tune logs every combination it tries.
    sub = db.session.get(Subject, make_subject(admin_client))
    job_id = tuning.start_auto_tune(sub, db.session.get(User, admin_client.admin_id)).jobID
    run_job(job_id, n_per_model=2)
    got = _texts(f"tune-{job_id}")
    assert got[0] == "Auto-tune started for POR101 (standard search)"
    tried = [t for t in got if t.startswith(("XGBoost 1/2", "XGBoost 2/2", "Random Forest 1/2", "Random Forest 2/2"))]
    assert len(tried) == 4 and "learning rate 0.03" in tried[0]
    assert got[-1].startswith("Saved as version 1.")
