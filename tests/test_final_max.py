# Tests for the final mark maximum.
from decimal import Decimal as D

import pytest
from sqlalchemy import exc, text

from app.db_models import Enrollment, Student, Subject, SubjectOffering, User, db
from app.ml_models.features import mark_to_tier
from app.records import RecordError, final_to_scale_20, parse_value


def pct_tier(mark, mx):
    # The tier worked out from the percentage.
    p = D(str(mark)) / D(str(mx))
    return 0 if p < D("0.5") else 1 if p < D("0.75") else 2


CASES = [("74.99", "100", "14.99"), ("75", "100", "15.00"), ("49.99", "100", "9.99"),
         ("50", "150", "6.66"), ("20", "20", "20.00"), ("112.49", "150", "14.99"), ("0", "100", "0.00")]


@pytest.mark.parametrize("mark,mx,want", CASES)
def test_final_to_scale_20_rounds_down(mark, mx, want):
    # Converted marks are always rounded down.
    assert final_to_scale_20(D(mark), D(mx)) == D(want)


@pytest.mark.parametrize("mark,mx,_", CASES)
def test_tier_matches_percentage(mark, mx, _):
    # Converting a mark never changes its tier.
    assert mark_to_tier(float(final_to_scale_20(D(mark), D(mx)))) == pct_tier(mark, mx)


def test_parse_final_uses_subject_max():
    # A final mark above the subject's maximum is refused.
    sub = Subject(subCode="X", subName="X", subNumSlots=2, subFinalMax=D("200"))
    assert parse_value("finalMark", "150", sub) == D("150")
    with pytest.raises(RecordError, match="from 0 to 200"):
        parse_value("finalMark", "201", sub)
    assert parse_value("finalMark", "90", final_cap=D("100")) == D("90")
    with pytest.raises(RecordError, match="from 0 to 20 "):
        parse_value("finalMark", "21")          # no subject: the old 0-20 default


def _enrollment(sub_max="100"):
    # Create a subject with one student.
    sub = Subject(subCode="FM1", subName="Final max", subNumSlots=2, subFinalMax=D(sub_max))
    u = User(userEmail="s1@x.test", userFullName="S One", userPasswordHash="x", userRole="S")
    db.session.add_all([sub, u]); db.session.flush()
    db.session.add(Student(userID=u.userID, studNo="S0001"))
    off = SubjectOffering(subID=sub.subID, offerSemester="2026-1", offerGroup="A")
    db.session.add(off); db.session.flush()
    e = Enrollment(userID=u.userID, offerID=off.offerID)
    db.session.add(e); db.session.commit()
    return sub, e


def test_new_subject_defaults_to_100(app):
    # A new subject is out of 100.
    sub = Subject(subCode="FM0", subName="d", subNumSlots=1)
    db.session.add(sub); db.session.commit()
    db.session.refresh(sub)
    assert sub.subFinalMax == D("100")


def test_db_rejects_final_above_max(app):
    # The database itself refuses a mark above the maximum.
    _sub, e = _enrollment("100")
    q = "UPDATE enrollment SET enrFinalMark=:m, enrStatus='C' WHERE userID=:u AND offerID=:o"
    db.session.execute(text(q), {"m": "100.00", "u": e.userID, "o": e.offerID}); db.session.commit()
    with pytest.raises(exc.DBAPIError, match="above the subject's final mark maximum"):
        db.session.execute(text(q), {"m": "100.01", "u": e.userID, "o": e.offerID})
    db.session.rollback()


def test_db_locks_final_max_after_marks(app):
    # The database locks the maximum once a final mark exists.
    sub, e = _enrollment("100")
    db.session.execute(text("UPDATE subject SET subFinalMax=200 WHERE subID=:s"), {"s": sub.subID})
    db.session.commit()   # no final mark yet: allowed
    db.session.execute(text("UPDATE enrollment SET enrFinalMark=150, enrStatus='C' WHERE userID=:u"), {"u": e.userID})
    db.session.commit()
    with pytest.raises(exc.DBAPIError, match="final mark maximum is locked"):
        db.session.execute(text("UPDATE subject SET subFinalMax=100 WHERE subID=:s"), {"s": sub.subID})
    db.session.rollback()
    db.session.execute(text("UPDATE subject SET subName='renamed' WHERE subID=:s"), {"s": sub.subID})
    db.session.commit()   # other columns stay editable


# endpoints
from app.db_models import CarryMark, DatasetRecord, Lecturer  # noqa: E402
from app.services import harvest  # noqa: E402
from tests.conftest import frame_to_csv, make_frame  # noqa: E402


def _new_subject(admin_client, code="FMX", **extra):
    # Create a subject as admin.
    r = admin_client.post("/admin/api/subjects", json={"code": code, "name": "Final max", "numSlots": 2, **extra})
    assert r.status_code == 201, r.json
    return r.json


def _upload(admin_client, sub_id, frame, **extra):
    # Upload a dataset as admin.
    return admin_client.post("/admin/api/datasets", json={"subID": sub_id, "fileName": "f.csv",
                                                          "text": frame_to_csv(frame), "commit": True, **extra})


def test_create_subject_final_max_default_and_custom(app, admin_client):
    # The maximum can be left out or chosen, but not 0.
    assert _new_subject(admin_client)["finalMax"] == 100
    assert _new_subject(admin_client, code="FMY", finalMax=200)["finalMax"] == 200
    r = admin_client.post("/admin/api/subjects", json={"code": "FMZ", "name": "z", "numSlots": 2, "finalMax": 0})
    assert r.status_code == 400


def test_upload_converts_final_out_of_100(app, admin_client):
    # Marks out of 100 are converted to 0-20 on upload.
    sub_id = _new_subject(admin_client)["subID"]
    df = make_frame(n=40)
    df["final_mark"] = df["final_mark"] * 5                      # the file is out of 100
    df.loc[0, "final_mark"] = 74.99
    df.loc[1, "final_mark"] = 120                                # above the maximum: rejected
    r = _upload(admin_client, sub_id, df, finalMax=100)
    assert r.status_code == 200, r.json
    assert r.json["bad"] == 1 and "finalMark" in r.json["reasons"][0] and "100" in r.json["reasons"][0]
    recs = DatasetRecord.query.filter_by(dsID=r.json["dsID"]).order_by(DatasetRecord.recNo).all()
    assert recs[0].recFinalMark == D("14.99")
    assert all(rec.recFinalMark <= 20 for rec in recs)


def test_upload_defaults_to_subject_final_max(app, admin_client):
    # An upload uses the subject's maximum if none is given.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    r = _upload(admin_client, sub_id, make_frame(n=40))          # 0-20 file, subject out of 20
    assert r.status_code == 200 and r.json["bad"] == 0
    rec = DatasetRecord.query.filter_by(dsID=r.json["dsID"]).first()
    assert 0 <= rec.recFinalMark <= 20


def test_upload_can_save_final_max_to_subject(app, admin_client):
    # An upload can also set the subject's maximum.
    sub_id = _new_subject(admin_client)["subID"]
    r = _upload(admin_client, sub_id, make_frame(n=40), finalMax=20, saveAsSubjectMax=True)
    assert r.status_code == 200 and "Final mark" in r.json["slotsSaved"]
    assert db.session.get(Subject, sub_id).subFinalMax == D("20")


def _class_with_lecturer(app, sub_id):
    # Create a class with a signed-in lecturer and one student.
    lu = User(userEmail="l@x.test", userFullName="Lect", userPasswordHash="x", userRole="L", userMustChangePassword=False)
    su = User(userEmail="s@x.test", userFullName="Stud", userPasswordHash="x", userRole="S")
    db.session.add_all([lu, su]); db.session.flush()
    db.session.add_all([Lecturer(userID=lu.userID, lectNo="L1"), Student(userID=su.userID, studNo="S1")])
    off = SubjectOffering(subID=sub_id, lectUserID=lu.userID, offerSemester="2026-1", offerGroup="A")
    db.session.add(off); db.session.flush()
    e = Enrollment(userID=su.userID, offerID=off.offerID)
    db.session.add(e); db.session.commit()
    client = app.test_client()
    with client.session_transaction() as s:
        s["uid"] = lu.userID
    return client, off, e


def test_lecturer_final_mark_uses_subject_max(app, admin_client):
    # A lecturer's final mark follows the subject's maximum.
    sub_id = _new_subject(admin_client, finalMax=200)["subID"]
    lect, off, e = _class_with_lecturer(app, sub_id)
    url = f"/lecturer/api/offerings/{off.offerID}/students/{e.userID}"
    bad = lect.patch(url, json={"finalMark": 201})
    assert bad.status_code == 400 and "200" in bad.json["error"]
    assert lect.patch(url, json={"finalMark": 150}).status_code == 200
    db.session.expire_all()
    assert db.session.get(Enrollment, (e.userID, e.offerID)).enrFinalMark == D("150")


def test_slots_final_max_locks_after_final_marks(app, admin_client):
    # The admin page locks the maximum once a final mark exists.
    sub_id = _new_subject(admin_client)["subID"]
    put = lambda fm: admin_client.put(f"/admin/api/subjects/{sub_id}/slots", json={"max": [20, 20], "finalMax": fm})
    assert put(150).status_code == 200
    got = admin_client.get(f"/admin/api/subjects/{sub_id}/slots").json
    assert got["finalMax"] == 150 and got["finalLocked"] is False
    _lect, _off, e = _class_with_lecturer(app, sub_id)
    e.enrFinalMark, e.enrStatus = D("120"), "C"
    db.session.commit()
    r = put(100)
    assert r.status_code == 409 and "locked" in r.json["error"]
    assert admin_client.get(f"/admin/api/subjects/{sub_id}/slots").json["finalLocked"] is True


def test_harvest_converts_final_rounding_down(app, admin_client):
    # Harvested final marks are converted and rounded down.
    sub_id = _new_subject(admin_client)["subID"]
    _lect, _off, e = _class_with_lecturer(app, sub_id)
    e.carry_marks.extend(CarryMark(userID=e.userID, offerID=e.offerID, cmSlot=k, cmMark=D("15")) for k in (1, 2))
    e.enrFinalMark, e.enrStatus = D("74.99"), "C"
    db.session.commit()
    ds = harvest(sub_id, admin_client.admin_id)
    assert DatasetRecord.query.filter_by(dsID=ds.dsID).one().recFinalMark == D("14.99")


def test_patch_subject_final_max_locked(app, admin_client):
    # Editing a subject can't change a locked maximum.
    s = _new_subject(admin_client)
    _lect, _off, e = _class_with_lecturer(app, s["subID"])
    e.enrFinalMark, e.enrStatus = D("80"), "C"
    db.session.commit()
    body = {"code": s["code"], "name": s["name"], "numSlots": 2}
    assert admin_client.patch(f"/admin/api/subjects/{s['subID']}", json={**body, "finalMax": 100}).status_code == 200
    r = admin_client.patch(f"/admin/api/subjects/{s['subID']}", json={**body, "finalMax": 200})
    assert r.status_code == 409 and "locked" in r.json["error"]


def test_upload_save_final_max_skipped_when_locked(app, admin_client):
    # An upload leaves a locked maximum as it is.
    sub_id = _new_subject(admin_client)["subID"]
    _lect, _off, e = _class_with_lecturer(app, sub_id)
    e.enrFinalMark, e.enrStatus = D("80"), "C"
    db.session.commit()
    r = _upload(admin_client, sub_id, make_frame(n=40), finalMax=20, saveAsSubjectMax=True)
    assert r.status_code == 200 and "Final mark" not in r.json["slotsSaved"]
    assert any(x.startswith("Final mark (locked") for x in r.json["slotsSkipped"])
    db.session.expire_all()
    assert db.session.get(Subject, sub_id).subFinalMax == D("100")
