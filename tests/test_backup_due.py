# Tests for the backup script; only the test database and a temporary folder are used.
import os
import subprocess
from datetime import datetime, timedelta

import pytest

from app import settings
from app.db_models import SystemSetting, db
from tests.conftest import MYSQL_BIN, ROOT, TEST_DB


@pytest.fixture
def run(app, tmp_path):
    # Runs the script and returns the backup folders afterwards.
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "m.json").write_text("{}")
    dest = tmp_path / "backups"
    dest.mkdir()

    def _run(*args, database=TEST_DB):
        r = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(ROOT / "deploy" / "backup-emse.ps1"), "-Dest", str(dest), "-MySqlBin", str(MYSQL_BIN),
                            "-Database", database, *args], capture_output=True, text=True, timeout=90,
                           env={**os.environ, "EMSE_ARTIFACT_ROOT": str(tmp_path / "models")})
        return r, sorted(p.name for p in dest.iterdir())
    _run.dest = dest
    return _run


def _old(dest, when, text="-- Dump completed\n"):
    # Make a pretend earlier backup.
    folder = dest / when.strftime("%Y%m%d-%H%M%S")
    folder.mkdir()
    (folder / "emse.sql").write_text(text)


def _set_hour(hour):
    # Save the chosen hour.
    db.session.add(SystemSetting(setKey=settings.BACKUP_KEY, setValue=str(hour)))
    db.session.commit()


def test_backup_waits_until_the_chosen_hour(run):
    # A backup made after the last chosen hour is enough; an older one is not.
    now = datetime.now()
    _set_hour(now.hour)
    _old(run.dest, now.replace(minute=0, second=0))
    r, names = run("-IfDue")
    assert r.returncode == 0 and len(names) == 1, r.stderr
    # The next hour is still to come, so yesterday's is the one that counts
    SystemSetting.query.update({"setValue": str((now.hour + 1) % 24)})
    db.session.commit()
    assert len(run("-IfDue")[1]) == 1


def test_backup_runs_when_due(run):
    # A backup older than the chosen hour leads to a new, finished one.
    now = datetime.now()
    _set_hour(now.hour)
    _old(run.dest, now.replace(minute=0, second=0) - timedelta(seconds=1))
    r, names = run("-IfDue")
    assert r.returncode == 0 and len(names) == 2, r.stderr
    assert (run.dest / names[-1] / "artifacts.zip").exists()
    assert settings.last_backup(run.dest).strftime("%Y%m%d-%H%M%S") == names[-1]


def test_unfinished_backup_does_not_count(run):
    # A half-written backup is not a reason to wait.
    _old(run.dest, datetime.now(), "CREATE TABLE half")
    r, _ = run("-IfDue")
    assert r.returncode == 0 and "Backup written" in r.stdout, r.stderr


def test_without_ifdue_it_always_runs(run):
    # Running the script by hand backs up straight away.
    _old(run.dest, datetime.now() - timedelta(seconds=5))
    assert len(run()[1]) == 2


def test_failed_backup_leaves_nothing_behind(run):
    # A failed backup cannot push out the good ones.
    r, names = run(database="emse_no_such_database")
    assert r.returncode != 0 and names == []
