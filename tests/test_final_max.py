"""Final mark maximum per subject: marks are stored as typed, tiered by
percentage, and converted to 0-20 (rounded down) only for training data."""
from decimal import Decimal as D

import pytest
from sqlalchemy import exc, text

from app.db_models import Enrollment, Student, Subject, SubjectOffering, User, db
from app.ml_models.features import mark_to_tier
from app.records import RecordError, final_to_scale_20, parse_value


def pct_tier(mark, mx):
    p = D(str(mark)) / D(str(mx))
    return 0 if p < D("0.5") else 1 if p < D("0.75") else 2


CASES = [("74.99", "100", "14.99"), ("75", "100", "15.00"), ("49.99", "100", "9.99"),
         ("50", "150", "6.66"), ("20", "20", "20.00"), ("112.49", "150", "14.99"), ("0", "100", "0.00")]


@pytest.mark.parametrize("mark,mx,want", CASES)
def test_final_to_scale_20_rounds_down(mark, mx, want):
    assert final_to_scale_20(D(mark), D(mx)) == D(want)


@pytest.mark.parametrize("mark,mx,_", CASES)
def test_tier_matches_percentage(mark, mx, _):
    assert mark_to_tier(float(final_to_scale_20(D(mark), D(mx)))) == pct_tier(mark, mx)


def test_parse_final_uses_subject_max():
    sub = Subject(subCode="X", subName="X", subNumSlots=2, subFinalMax=D("200"))
    assert parse_value("finalMark", "150", sub) == D("150")
    with pytest.raises(RecordError, match="from 0 to 200"):
        parse_value("finalMark", "201", sub)
    assert parse_value("finalMark", "90", final_cap=D("100")) == D("90")
    with pytest.raises(RecordError, match="from 0 to 20 "):
        parse_value("finalMark", "21")          # no subject: the old 0-20 default


def _enrollment(sub_max="100"):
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
    sub = Subject(subCode="FM0", subName="d", subNumSlots=1)
    db.session.add(sub); db.session.commit()
    db.session.refresh(sub)
    assert sub.subFinalMax == D("100")


def test_db_rejects_final_above_max(app):
    _sub, e = _enrollment("100")
    q = "UPDATE enrollment SET enrFinalMark=:m, enrStatus='C' WHERE userID=:u AND offerID=:o"
    db.session.execute(text(q), {"m": "100.00", "u": e.userID, "o": e.offerID}); db.session.commit()
    with pytest.raises(exc.DBAPIError, match="above the subject's final mark maximum"):
        db.session.execute(text(q), {"m": "100.01", "u": e.userID, "o": e.offerID})
    db.session.rollback()


def test_db_locks_final_max_after_marks(app):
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
