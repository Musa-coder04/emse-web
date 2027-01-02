# Removing every student from a class at once.
import pytest

from app.db_models import AuditLog, CarryMark, Enrollment, Prediction, Student, SubjectOffering, User, db
from tests.conftest import make_subject
from tests.test_final_max import _class_with_lecturer


@pytest.fixture
def room(app, admin_client):
    # A class with three students, and another class that must stay as it is.
    lect, off, _ = _class_with_lecturer(app, make_subject(admin_client))
    other = SubjectOffering(subID=off.subID, lectUserID=off.lectUserID, offerSemester="2026-1", offerGroup="B")
    db.session.add(other); db.session.flush()
    for no in ("S2", "S3"):
        u = User(userEmail=f"{no}@x.test", userFullName=no, userPasswordHash="x", userRole="S")
        db.session.add(u); db.session.flush()
        db.session.add(Student(userID=u.userID, studNo=no)); db.session.flush()
        db.session.add_all([Enrollment(userID=u.userID, offerID=off.offerID, enrAbsences=4),
                            Enrollment(userID=u.userID, offerID=other.offerID)])
    db.session.commit()
    return lect, off.offerID, other.offerID


def _count(offer_id):
    # How many students a class has now.
    db.session.rollback()
    return Enrollment.query.filter_by(offerID=offer_id).count()


def test_removes_everyone_and_keeps_accounts(room):
    # The class is emptied and logged; accounts and other classes stay.
    lect, off, other = room
    url = f"/lecturer/api/offerings/{off}"
    r = lect.delete(f"{url}/students")
    assert r.status_code == 200 and r.json == {"removed": 3}
    assert _count(off) == 0 and _count(other) == 2 and Student.query.count() == 3
    log = AuditLog.query.filter_by(logAction="REMOVE_ALL_ENROLLMENTS").one()
    assert log.logEntityID == str(off) and [s["absences"] for s in log.logDetail["old"]] == [None, 4, 4]
    assert lect.delete(f"{url}/students").json == {"removed": 0}      # already empty
    assert AuditLog.query.filter_by(logAction="REMOVE_ALL_ENROLLMENTS").count() == 1
    assert lect.post(f"{url}/release").status_code == 200             # an empty class can be released


@pytest.mark.parametrize("kind", ["carry", "final"])
def test_one_mark_stops_it(room, kind):
    # One student with a mark means nobody is removed.
    lect, off, _ = room
    e = Enrollment.query.filter_by(offerID=off).first()
    if kind == "carry":
        db.session.add(CarryMark(userID=e.userID, offerID=off, cmSlot=1, cmMark=0))   # a mark of 0 counts too
    else:
        e.enrFinalMark, e.enrStatus = 5, "C"
    db.session.commit()
    r = lect.delete(f"/lecturer/api/offerings/{off}/students")
    assert r.status_code == 409 and "1 student has marks" in r.json["error"]
    assert _count(off) == 3


def test_leftover_predictions_go_too(app, admin_client):
    # A prediction whose marks were cleared does not block the removal.
    from tests.test_lecturer_reasons import _predicted_class
    lect, url, student = _predicted_class(app, admin_client)
    assert lect.delete(f"{url}/students").status_code == 409
    assert lect.patch(student, json={"cm": [None, None]}).status_code == 200
    assert lect.delete(f"{url}/students").json == {"removed": 1}
    db.session.rollback()
    assert Prediction.query.count() == 0


def test_closed_or_someone_elses_class_is_refused(room, admin_client):
    # Only the class's own lecturer can do this, and only while it is open.
    lect, off, _ = room
    url = f"/lecturer/api/offerings/{off}/students"
    assert admin_client.delete(url).status_code == 403
    o = db.session.get(SubjectOffering, off)
    o.offerClosedAt = db.func.now(); db.session.commit()
    assert lect.delete(url).status_code == 409
    o = db.session.get(SubjectOffering, off)
    o.offerClosedAt = None; o.lectUserID = None; db.session.commit()
    assert lect.delete(url).status_code == 404 and _count(off) == 3
