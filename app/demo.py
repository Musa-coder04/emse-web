"""Demo data for trying the prototype locally (`flask --app wsgi seed-demo`).
Every demo account uses the password Passw0rd! and does not need a reset.

What it sets up (all made up; the training records are synthetic):
- admin, two lecturers (Dr. Aiman, Dr. Farah) and 16 students
- four subjects: CS101, CS204, MA110 (CM3/CM4 out of 50/100) and IS230
  (coursework only, group project)
- a synthetic training dataset per subject, a trained model per subject
  (unless --no-train), and current predictions for the open classes
- current semester classes with ongoing, withdrawn and complete students
- a closed class from last semester (finished, not harvested yet, so the
  admin can try Harvest), and two unclaimed classes for claiming
Running it again adds only what is missing."""
import datetime as dt
import hashlib
import random
from decimal import Decimal

from werkzeug.security import generate_password_hash

from .db_models import (CarryMark, Dataset, DatasetRecord, Enrollment, Lecturer, MlModel, Prediction, Student,
                        Subject, SubjectOffering, SubjectSlot, User, db)

PASSWORD = "Passw0rd!"
SEM_NOW, SEM_PAST = "2026/2027-1", "2025/2026-2"

LECTURERS = [("aiman@emse.local", "Dr. Aiman", "L0001"), ("farah@emse.local", "Dr. Farah Nadia", "L0002")]
# code, name, slots, assessment type (E exam + coursework, C coursework only)
SUBJECTS = [("CS101", "Intro to Programming", 3, "E"), ("CS204", "Data Structures", 2, "E"),
            ("MA110", "Discrete Mathematics", 4, "E"), ("IS230", "Group Project Studio", 3, "C")]
SLOT_MAX = {"MA110": {3: 50, 4: 100}, "IS230": {3: 40}}  # other slots keep the default of 20

STUDENT_NAMES = {
    "2023145001": "Nurul Aisyah", "2023145014": "Aiman Hakim", "2023145022": "Siti Zulaikha",
    "2023145037": "Kevin Tan", "2023145048": "Musa Aziz", "2023146005": "Lim Wei Ling",
    "2023147003": "Amirah Sofea", "2023145052": "Harith Iskandar", "2023145063": "Priya Devi",
    "2023145071": "Danial Haziq", "2023145085": "Farhana Idris", "2023145090": "Jason Lee",
    "2023145104": "Nur Izzati", "2023145117": "Arif Ramli", "2022144021": "Hafiz Rahman",
    "2022144035": "Chong Mei Yee",
}

# (subject, semester, group, lecturer email or None, closed?)
OFFERINGS = [
    ("CS101", SEM_NOW, "A", "aiman@emse.local", False),
    ("CS204", SEM_NOW, "A", "aiman@emse.local", False),
    ("MA110", SEM_NOW, "A", "aiman@emse.local", False),
    ("IS230", SEM_NOW, "A", "farah@emse.local", False),
    ("CS101", SEM_NOW, "B", None, False),    # open to claim
    ("CS204", SEM_NOW, "B", None, False),    # open to claim
    ("CS101", SEM_PAST, "A", "aiman@emse.local", True),  # finished and closed
]

# (studNo, subject, semester, group): (raw carry marks, absences, study time, past failures,
#  activities, final mark or None, withdrawn?)
ENROLLMENTS = {
    # CS101 A: three slots, all out of 20
    ("2023145001", "CS101", SEM_NOW, "A"): ([15.5, 16], 1, 3, 0, 1, None, False),
    ("2023145014", "CS101", SEM_NOW, "A"): ([12, 11.5], 3, 2, 0, 1, None, False),
    ("2023145022", "CS101", SEM_NOW, "A"): ([9.5, 8], 6, 1, 1, 0, None, False),
    ("2023145037", "CS101", SEM_NOW, "A"): ([6, 5.5], 9, 1, 2, 0, None, False),
    ("2023145048", "CS101", SEM_NOW, "A"): ([14, 15], 2, 3, 0, 1, None, False),
    ("2023145052", "CS101", SEM_NOW, "A"): ([11], 4, 2, 0, 1, None, False),
    ("2023145063", "CS101", SEM_NOW, "A"): ([17.5, 18, 16.5], 0, 4, 0, 1, None, False),
    ("2023145071", "CS101", SEM_NOW, "A"): ([7.5], 12, 1, 1, 0, None, True),
    # CS204 A: two slots
    ("2023145001", "CS204", SEM_NOW, "A"): ([14, 15], 0, 3, 0, 1, None, False),
    ("2023145022", "CS204", SEM_NOW, "A"): ([10, 9], 5, 2, 1, 0, None, False),
    ("2023145048", "CS204", SEM_NOW, "A"): ([12, 12.5], 2, 2, 0, 1, None, False),
    ("2023146005", "CS204", SEM_NOW, "A"): ([13, 12.5], 4, 2, 0, 1, 13, False),
    ("2023145085", "CS204", SEM_NOW, "A"): ([8], 7, 1, 1, 0, None, False),
    ("2023145090", "CS204", SEM_NOW, "A"): ([16, 17], 1, 3, 0, 1, None, False),
    # MA110 A: CM3 out of 50, CM4 out of 100
    ("2023145014", "MA110", SEM_NOW, "A"): ([11, 12], 2, 2, 0, 1, None, False),
    ("2023145037", "MA110", SEM_NOW, "A"): ([5, 4.5], 10, 1, 2, 0, None, False),
    ("2023145048", "MA110", SEM_NOW, "A"): ([13, 12, 31], 1, 2, 0, 0, None, False),
    ("2023147003", "MA110", SEM_NOW, "A"): ([16.5, 17, 44, 88], 0, 3, 0, 1, 17, False),
    ("2023145104", "MA110", SEM_NOW, "A"): ([9, 10.5, 22], 5, 2, 1, 1, None, False),
    # IS230 A: coursework only (CM3 is the group project, out of 40)
    ("2023145052", "IS230", SEM_NOW, "A"): ([14], 2, 2, 0, 1, None, False),
    ("2023145063", "IS230", SEM_NOW, "A"): ([16, 15.5], 0, 3, 0, 1, None, False),
    ("2023145085", "IS230", SEM_NOW, "A"): ([9.5, 8], 6, 1, 1, 0, None, False),
    ("2023145117", "IS230", SEM_NOW, "A"): ([12, 13], 3, 2, 0, 1, None, False),
    ("2023145104", "IS230", SEM_NOW, "A"): ([11, 12.5, 30], 2, 2, 0, 1, 14.5, False),
    # CS101 A last semester: everyone finished or withdrew, class closed
    ("2022144021", "CS101", SEM_PAST, "A"): ([13, 14, 12.5], 2, 2, 0, 1, 13.5, False),
    ("2022144035", "CS101", SEM_PAST, "A"): ([17, 16.5, 18], 0, 3, 0, 1, 17.5, False),
    ("2023145117", "CS101", SEM_PAST, "A"): ([6.5, 7], 11, 1, 2, 0, 8, False),
    ("2023145090", "CS101", SEM_PAST, "A"): ([10], 9, 1, 1, 0, None, True),
}


def _user(email, name, role):
    u = User.query.filter_by(userEmail=email).first()
    if u is None:
        u = User(userEmail=email, userFullName=name, userRole=role, userIsActive=True,
                 userPasswordHash=generate_password_hash(PASSWORD), userMustChangePassword=False)
        db.session.add(u)
        db.session.flush()
    return u


def _synthetic_records(num_slots: int, n: int, seed: int) -> list[dict]:
    """Made-up finished students on the 0-20 scale. Final mark follows the carry
    marks plus behaviour, with noise; a few records stop early (later CMs blank)
    so masking has something real to learn from."""
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        ability = rnd.uniform(3, 19)
        absences = max(0, int(rnd.gauss(12 - ability * 0.55, 2.5)))
        study = min(4, max(1, round(ability / 5 + rnd.uniform(-0.8, 0.8))))
        fails = rnd.choice([0, 0, 0, 1, 2]) if ability < 10 else rnd.choice([0, 0, 0, 0, 1])
        act = 1 if rnd.random() < min(0.95, ability / 18) else 0
        cms = [min(20, max(0, round(ability + rnd.gauss(0, 2.2), 1))) for _ in range(num_slots)]
        if rnd.random() < 0.1:  # incomplete record: keep CM1..CMj only
            j = max(2, rnd.randint(1, num_slots))  # training records always have CM1 and CM2
            cms = cms[:j] + [None] * (num_slots - j)
        trend = 0.15 * (cms[-1] - cms[0]) if cms[-1] is not None else 0
        final = ability + trend + 0.6 * (study - 2.5) - 0.25 * absences + 0.6 * act - 0.8 * fails + rnd.gauss(0, 1.6)
        out.append({"cms": cms, "absences": absences, "study": study, "fails": fails, "act": act,
                    "final": min(20, max(0, round(final, 1)))})
    return out


def _seed_dataset(sub: Subject, admin: User, seed: int) -> Dataset | None:
    if Dataset.query.filter_by(subID=sub.subID).first():
        return None
    recs = _synthetic_records(sub.subNumSlots, 320, seed)
    name = f"{sub.subCode.lower()}_past_cohorts_demo.csv"
    ds = Dataset(subID=sub.subID, uploadedBy=admin.userID, dsSource="C", dsFileName=name,
                 dsFileHash=hashlib.sha256(f"emse-demo-{sub.subCode}-{seed}".encode()).hexdigest(),
                 dsRowCount=len(recs))
    db.session.add(ds)
    db.session.flush()
    d = lambda v: None if v is None else Decimal(str(v))  # noqa: E731
    for i, r in enumerate(recs, start=1):
        cm = r["cms"] + [None] * (5 - len(r["cms"]))
        db.session.add(DatasetRecord(dsID=ds.dsID, recNo=i, recCm1=d(cm[0]), recCm2=d(cm[1]), recCm3=d(cm[2]),
                                     recCm4=d(cm[3]), recCm5=d(cm[4]), recAbsences=r["absences"],
                                     recStudyTime=r["study"], recPastFailures=r["fails"],
                                     recActivities=r["act"], recFinalMark=d(r["final"])))
    return ds


def seed(train: bool = True, artifact_root=None, log=print) -> str:
    admin = _user("admin@emse.local", "System Admin", "A")
    lects = {}
    for email, name, no in LECTURERS:
        u = _user(email, name, "L")
        if not db.session.get(Lecturer, u.userID):
            db.session.add(Lecturer(userID=u.userID, lectNo=no))
        lects[email] = u
    subs = {}
    for code, name, slots, assess in SUBJECTS:
        sub = Subject.query.filter_by(subCode=code).first()
        if sub is None:
            sub = Subject(subCode=code, subName=name, subNumSlots=slots, subAssessType=assess,
                          subFinalMax=20)  # demo final marks are 0-20
            db.session.add(sub)
            db.session.flush()
            for k, v in SLOT_MAX.get(code, {}).items():
                db.session.add(SubjectSlot(subID=sub.subID, cmSlot=k, slotMax=Decimal(v)))
        subs[code] = sub
    db.session.flush()

    offers = {}
    for code, sem, group, lect, _closed in OFFERINGS:
        sub = subs[code]
        off = SubjectOffering.query.filter_by(subID=sub.subID, offerSemester=sem, offerGroup=group).first()
        if off is None:
            off = SubjectOffering(subID=sub.subID, offerSemester=sem, offerGroup=group,
                                  lectUserID=lects[lect].userID if lect else None)
            db.session.add(off)
            db.session.flush()
        offers[(code, sem, group)] = off

    for (no, code, sem, group), (cms, ab, st, fail, act, final, withdrawn) in ENROLLMENTS.items():
        u = _user(f"{no}@student.emse.local", STUDENT_NAMES[no], "S")
        if not db.session.get(Student, u.userID):
            db.session.add(Student(userID=u.userID, studNo=no))
            db.session.flush()
        off = offers[(code, sem, group)]
        if db.session.get(Enrollment, (u.userID, off.offerID)):
            continue
        e = Enrollment(userID=u.userID, offerID=off.offerID, enrAbsences=ab, enrStudyTime=st,
                       enrPastFailures=fail, enrActivities=act,
                       enrFinalMark=None if final is None else Decimal(str(final)),
                       enrStatus="W" if withdrawn else ("O" if final is None else "C"))
        db.session.add(e)
        for k, v in enumerate(cms, start=1):
            e.carry_marks.append(CarryMark(userID=u.userID, offerID=off.offerID, cmSlot=k, cmMark=Decimal(str(v))))
    db.session.flush()

    for code, sem, group, _lect, closed in OFFERINGS:
        off = offers[(code, sem, group)]
        if closed and off.offerClosedAt is None:
            off.offerClosedAt = dt.datetime(2026, 7, 10, 17, 0)
    datasets = {code: _seed_dataset(sub, admin, seed=i) for i, (code, sub) in enumerate(subs.items(), start=11)}
    db.session.commit()

    if train:
        from flask import current_app

        from .services import run_prediction, train_subject_model
        artifact_root = artifact_root or current_app.config["ARTIFACT_ROOT"]

        for code, sub in subs.items():
            if MlModel.query.filter_by(subID=sub.subID, modelAlgorithm="X", modelIsActive=True).first():
                continue
            ds_ids = [d.dsID for d in Dataset.query.filter_by(subID=sub.subID)]
            saved, _meta, metrics, *_ = train_subject_model(sub, ds_ids, artifact_root)
            log(f"  trained {code} v{saved['version']}: "
                + ", ".join(f"CM{k} F1 {m['macro_f1']:.2f}" for k, m in metrics["xgboost"].items()))
        db.session.commit()
        n = 0
        for (code, sem, group), off in offers.items():
            if off.offerClosedAt is not None or off.lectUserID is None:
                continue
            for e in Enrollment.query.filter_by(offerID=off.offerID, enrStatus="O"):
                if not e.carry_marks or Prediction.query.filter_by(
                        userID=e.userID, offerID=e.offerID, predIsCurrent=True).first():
                    continue
                try:
                    run_prediction(e, off.lectUserID)
                    n += 1
                except Exception as err:  # noqa: BLE001  (e.g. coursework-only, all marks in)
                    log(f"  no prediction for {code} {group} student {e.userID}: {err}")
        log(f"  {n} predictions run")
    return ("Demo data ready. Log in as admin@emse.local, aiman@emse.local, farah@emse.local "
            f"or 2023145048@student.emse.local with password {PASSWORD}.")
