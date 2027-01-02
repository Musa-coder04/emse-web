# Shared test fixtures; uses a separate emse_test database.
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
MYSQL_BIN = Path(os.environ.get("EMSE_MYSQL_BIN", r"C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin"))
TEST_DB = os.environ.get("EMSE_TEST_DB", "emse_test")  # Another name lets test files run side by side
TEST_URL = f"mysql+pymysql://root@127.0.0.1/{TEST_DB}?charset=utf8mb4"


def make_frame(n: int = 200, slots: int = 2, seed: int = 0) -> pd.DataFrame:
    # Make synthetic training data.
    rng = np.random.default_rng(seed)
    final = rng.integers(3, 20, n).astype(float)
    cms, prev = {}, final
    for k in range(slots, 0, -1):          # last CM closest to the final mark
        prev = np.clip(prev + rng.integers(-2, 3, n), 0, 20).astype(float)
        cms[f"CM{k}"] = prev
    df = pd.DataFrame({f"CM{k}": cms[f"CM{k}"] for k in range(1, slots + 1)})
    df["absences"] = rng.integers(0, 11, n).astype(float)
    df["study_time"] = rng.integers(1, 5, n).astype(float)
    df["past_failures"] = rng.integers(0, 3, n).astype(float)
    df["activities"] = rng.integers(0, 2, n).astype(float)
    df["final_mark"] = final
    return df


def frame_to_csv(df: pd.DataFrame) -> str:
    # Convert the test data to an upload CSV.
    names = {f"CM{k}": f"cm{k}" for k in range(1, 6)}
    names.update(study_time="studyTime", past_failures="pastFailures", final_mark="finalMark")
    out = df.rename(columns=names)
    return out.to_csv(sep=";", index=False, float_format="%g")


def _mysql(sql: str) -> None:
    # Run SQL with the mysql program.
    subprocess.run([str(MYSQL_BIN / "mysql.exe"), "-u", "root", "-h", "127.0.0.1",
                    "--default-character-set=utf8mb4"],
                   input=sql, text=True, encoding="utf-8", check=True, capture_output=True)


@pytest.fixture(scope="session")
def db_url():
    # Create a fresh test database once per test session.
    schema = (ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
    schema = schema.replace("CREATE DATABASE IF NOT EXISTS emse", f"CREATE DATABASE IF NOT EXISTS {TEST_DB}", 1)
    schema = re.sub(r"(?m)^USE emse;", f"USE {TEST_DB};", schema, count=1)
    try:
        _mysql(f"DROP DATABASE IF EXISTS {TEST_DB};")
        _mysql(schema)
    except (OSError, subprocess.CalledProcessError) as err:
        pytest.skip(f"MySQL not reachable: {getattr(err, 'stderr', err)}")
    return TEST_URL


class _Launcher:
    # Fake launcher that starts nothing.
    def __init__(self):
        # Start with no launches.
        self.calls = []

    def __call__(self, job_id):
        # Remember the job and return a fake process number.
        self.calls.append((job_id,))
        return 999999


@pytest.fixture
def app(db_url, tmp_path):
    # The app with an empty test database, for each test.
    from app import create_app
    from app.config import Config
    from app.db_models import db

    launcher = _Launcher()

    class TestConfig(Config):
        # Settings used only in tests.
        TESTING = True
        SQLALCHEMY_DATABASE_URI = db_url
        ARTIFACT_ROOT = tmp_path / "artifacts"
        STEP_LOG_DIR = tmp_path / "steps"
        TUNING_STARTUP_SWEEP = False
        TUNING_LAUNCHER = launcher

    application = create_app(TestConfig)
    application.launched = launcher.calls
    with application.app_context():
        tables = [r[0] for r in db.session.execute(db.text(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = :s AND table_type = 'BASE TABLE'"), {"s": TEST_DB})]
        db.session.execute(db.text("SET FOREIGN_KEY_CHECKS = 0"))
        for t in tables:
            db.session.execute(db.text(f"TRUNCATE TABLE `{t}`"))
        db.session.execute(db.text("SET FOREIGN_KEY_CHECKS = 1"))
        db.session.commit()
        yield application
        db.session.remove()


@pytest.fixture
def admin_client(app):
    # A browser signed in as admin.
    from app.db_models import User, db

    admin = User(userEmail="admin@test.local", userFullName="Test Admin", userPasswordHash="x",
                 userMustChangePassword=False, userRole="A")
    db.session.add(admin)
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as s:
        s["uid"] = admin.userID
    client.admin_id = admin.userID
    return client


def make_subject(admin_client, code: str = "POR101", assess: str = "E", slots: int = 2,
                 frame: pd.DataFrame | None = None) -> int:
    # Create a subject with one dataset.
    r = admin_client.post("/admin/api/subjects",
                          json={"code": code, "name": f"{code} test", "numSlots": slots, "assessType": assess,
                                "finalMax": 20})  # make_frame's final marks are 0-20
    assert r.status_code == 201, r.json
    sub_id = r.json["subID"]
    df = make_frame(slots=slots) if frame is None else frame
    r = admin_client.post("/admin/api/datasets", json={"subID": sub_id, "fileName": f"{code}.csv",
                                                       "text": frame_to_csv(df), "commit": True})
    assert r.status_code == 200 and r.json.get("dsID"), r.json
    return sub_id
