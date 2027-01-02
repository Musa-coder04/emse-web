# Each imported account gets its own password.
from werkzeug.security import check_password_hash

from app import settings
from app.db_models import User
from app.routes import admin

URL = "/admin/api/users/import"
HEADER = "email;fullName;role;studNo;lectNo\n"


def test_each_account_gets_its_own_password(admin_client):
    # Each account gets its own starting password and must change it.
    text = HEADER + "".join(f"s{i}@x.test;Stud {i};S;N{i};\n" for i in range(5)) + "l@x.test;Lect;L;;L9\n"
    r = admin_client.post(URL, json={"fileName": "a.csv", "text": text, "commit": True})
    assert r.status_code == 200 and r.json["committed"] == 6, r.json
    for email, no, role in [(f"s{i}@x.test", f"N{i}", "S") for i in range(5)] + [("l@x.test", "L9", "L")]:
        u = User.query.filter_by(userEmail=email).one()
        assert check_password_hash(u.userPasswordHash, admin.default_password(no, role))
        assert u.userMustChangePassword


def test_preview_estimates_the_wait(admin_client, monkeypatch):
    # The preview estimates the time and creates nothing.
    monkeypatch.setattr(admin, "_hash_sec", 0.5)
    monkeypatch.setattr(settings, "hash_workers", lambda: 2)
    text = HEADER + "".join(f"s{i}@x.test;Stud {i};S;N{i};\n" for i in range(100))
    r = admin_client.post(URL, json={"text": text, "commit": False})
    assert r.json["new"] == 100 and r.json["estimateSec"] == 37
    assert admin_client.post(URL, json={"text": HEADER, "commit": False}).json["estimateSec"] == 0
    assert User.query.filter_by(userRole="S").count() == 0
