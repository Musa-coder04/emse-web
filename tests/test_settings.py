# Tests for the System Settings page.
import os
from datetime import datetime

import pytest

from app import settings
from app.db_models import AuditLog, SystemSetting
from app.routes import admin

URL = "/admin/api/settings"
DONE = "-- Dump completed on 2027-01-02  2:00:01\n"


def _backup(folder, name, text=DONE):
    # Make a pretend backup.
    (folder / name).mkdir(parents=True)
    (folder / name / "emse.sql").write_text(text, encoding="utf-8")


def test_defaults(admin_client, app, tmp_path):
    # A new system backs up at 02:00, picks the workers itself and hides nobody.
    app.config["BACKUP_DIR"] = tmp_path / "none"
    d = admin_client.get(URL).json
    assert d["backupHour"] == 2 and d["lastBackup"] is None and d["hideDisabled"] is False
    assert d["workers"] == {"choice": "auto", "max": settings.usable_cores(), "auto": min(4, settings.usable_cores())}
    assert d["versions"]["xgboost"] == "3.4.1" and d["versions"]["scikit-learn"] == "1.9.1" and d["versions"]["python"]


def test_changes_are_saved_and_logged(admin_client, monkeypatch):
    # Each change is saved and logged once.
    monkeypatch.setattr(settings, "usable_cores", lambda: 8)
    r = admin_client.put(URL, json={"backupHour": 23, "hashWorkers": 6, "hideDisabled": True})
    assert r.status_code == 200
    assert r.json["backupHour"] == 23 and r.json["workers"]["choice"] == "6" and r.json["hideDisabled"] is True
    assert settings.hash_workers() == 6
    admin_client.put(URL, json={"backupHour": 23})   # the same value again is not a change
    assert AuditLog.query.filter_by(logAction="SETTING_CHANGE").count() == 3


@pytest.mark.parametrize("bad", [
    {"backupHour": 24}, {"backupHour": -1}, {"backupHour": "2"}, {"backupHour": True}, {"backupHour": 2.5},
    {"hashWorkers": 0}, {"hashWorkers": 9}, {"hashWorkers": "many"}, {"hashWorkers": None},
    {"hideDisabled": 1}, {"somethingElse": 1}, {}, [], "x"])
def test_bad_values_save_nothing(admin_client, monkeypatch, bad):
    # One bad value refuses the whole change.
    monkeypatch.setattr(settings, "usable_cores", lambda: 8)
    body = {"backupHour": 5, **bad} if isinstance(bad, dict) and bad and "backupHour" not in bad else bad
    assert admin_client.put(URL, json=body).status_code == 422
    assert SystemSetting.query.count() == 0


def test_workers_never_exceed_this_computer(admin_client, monkeypatch):
    # A number saved on a bigger computer is lowered here.
    monkeypatch.setattr(settings, "usable_cores", lambda: 8)
    admin_client.put(URL, json={"hashWorkers": 8})
    monkeypatch.setattr(settings, "usable_cores", lambda: 2)
    assert settings.hash_workers() == 2 and admin_client.get(URL).json["workers"]["choice"] == "2"


def test_usable_cores_is_sensible():
    # The maximum comes from the operating system.
    assert 1 <= settings.usable_cores() <= os.cpu_count()


def test_import_uses_the_chosen_workers(admin_client, monkeypatch):
    # An import secures as many passwords at once as the setting says.
    monkeypatch.setattr(settings, "usable_cores", lambda: 8)
    admin_client.put(URL, json={"hashWorkers": 3})
    used, real = [], admin.ThreadPoolExecutor
    monkeypatch.setattr(admin, "ThreadPoolExecutor", lambda n: used.append(n) or real(n))
    text = "email;fullName;role;studNo\na@x.test;A;S;N1\n"
    assert admin_client.post("/admin/api/users/import", json={"text": text, "commit": True}).status_code == 200
    assert used == [3]


def test_last_backup_skips_unfinished_ones(tmp_path):
    # Only a finished backup counts.
    _backup(tmp_path, "20270101-020000")
    _backup(tmp_path, "20270102-020000", "CREATE TABLE half")
    _backup(tmp_path, "notes")
    assert settings.last_backup(tmp_path) == datetime(2027, 1, 1, 2, 0)


def test_damaged_saved_values_fall_back(app, admin_client):
    # A damaged saved value falls back to the default.
    from app.db_models import db
    for k, v in ((settings.BACKUP_KEY, "99"), (settings.WORKERS_KEY, "lots"), (settings.HIDE_KEY, "maybe")):
        db.session.add(SystemSetting(setKey=k, setValue=v, userID=admin_client.admin_id))
    db.session.commit()
    assert settings.backup_hour() == 2 and settings.worker_choice() == "auto" and settings.hide_disabled() is False
