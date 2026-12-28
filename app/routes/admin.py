from concurrent.futures import ThreadPoolExecutor
import hashlib
import math
import os
from pathlib import Path
import re
import time
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, current_app, jsonify, render_template, request
from sqlalchemy import func
from werkzeug.security import generate_password_hash

from ..db_models import (CarryMark, Dataset, DatasetRecord, Enrollment, Lecturer, MlModel, Student,
                         Subject, SubjectOffering, SubjectSlot, TuningJob, User, db)
from ..ml_models.features import MIN_TRAIN_SLOTS
from ..records import (DEFAULT_SLOT_MAX, RecordError, final_to_scale_20, norm_key, parse_csv_text, parse_value,
                       slot_max_map, to_scale_20)
from ..services import audit, harvest, models_overview
from .. import steps, tuning
from .auth import role_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.get("/dashboard")
@role_required("A", allow_must_change=True)
def dashboard(user):
    return render_template("admin/dashboard.html")


# ---------------------------------------------------------------- users
def default_password(no: str, role: str) -> str:
    """ID + symbol + role (CLAUDE.md). VERIFY the exact format; it lives in config."""
    fmt = current_app.config.get("DEFAULT_PASSWORD_FORMAT", "{no}@{role}")
    return fmt.format(no=no, role={"S": "student", "L": "lecturer"}[role])


@bp.get("/api/overview")
@role_required("A")
def overview(user):
    counts = dict(db.session.query(User.userRole, func.count()).group_by(User.userRole).all())
    return jsonify(total=sum(counts.values()), admins=counts.get("A", 0),
                   lecturers=counts.get("L", 0), students=counts.get("S", 0))


@bp.get("/api/users")
@role_required("A")
def users(user):
    offerings = dict(db.session.query(SubjectOffering.lectUserID, func.count())
                     .filter(SubjectOffering.offerClosedAt.is_(None))
                     .group_by(SubjectOffering.lectUserID).all())
    enrolled = {uid for (uid,) in db.session.query(Enrollment.userID).distinct()}
    taught = {uid for (uid,) in db.session.query(SubjectOffering.lectUserID).distinct()}
    out = []
    for u in User.query.order_by(User.userRole, User.userFullName).all():
        no = u.student.studNo if u.userRole == "S" and u.student else \
            u.lecturer.lectNo if u.userRole == "L" and u.lecturer else ""
        out.append({"id": u.userID, "name": u.userFullName, "email": u.userEmail, "role": u.userRole,
                    "no": no, "active": int(u.userIsActive), "must": int(u.userMustChangePassword),
                    "offerings": offerings.get(u.userID, 0),
                    "hasRecords": u.userID in (enrolled if u.userRole == "S" else taught)})
    return jsonify(me=user.userID, users=out)


@bp.post("/api/users/<int:user_id>/active")
@role_required("A")
def set_active(user, user_id):
    u = db.session.get(User, user_id) or abort(404)
    value = bool((request.get_json(force=True) or {}).get("active"))
    if u.userID == user.userID:
        return jsonify(error="You cannot disable your own account."), 400
    if not value and u.userRole == "L" and SubjectOffering.query.filter_by(lectUserID=u.userID, offerClosedAt=None).count():
        return jsonify(error=f"Reassign or close {u.userFullName}'s open classes before disabling."), 400
    audit(user.userID, "USER_REACTIVATE" if value else "USER_DISABLE", "user", u.userID,
          {"userIsActive": {"old": int(u.userIsActive), "new": int(value)}})
    u.userIsActive = value
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/api/users/<int:user_id>/role")
@role_required("A")
def change_role(user, user_id):
    """Fix an account created with the wrong role. Body: {"role": "S"|"L", "no": "..."}.
    Only between student and lecturer, and only while the account has no class
    records, so no marks, predictions or classes change hands."""
    u = db.session.get(User, user_id) or abort(404)
    data = request.get_json(force=True) or {}
    role, no = str(data.get("role") or ""), str(data.get("no") or "").strip()
    if u.userRole not in ("S", "L") or role not in ("S", "L") or role == u.userRole:
        return jsonify(error="A role can only be changed between Student and Lecturer."), 400
    if u.userRole == "S" and Enrollment.query.filter_by(userID=u.userID).count():
        return jsonify(error=f"{u.userFullName} is in a class. The lecturer has to remove them first."), 409
    if u.userRole == "L" and SubjectOffering.query.filter_by(lectUserID=u.userID).count():
        return jsonify(error=f"{u.userFullName} has classes. Reassign them first."), 409
    if not no or len(no) > 20:
        return jsonify(error="Enter an ID number of up to 20 characters."), 400
    # Their own current number is fine: it is often the right one, typed into the wrong column.
    if (Student.query.filter(Student.studNo == no, Student.userID != u.userID).count()
            or Lecturer.query.filter(Lecturer.lectNo == no, Lecturer.userID != u.userID).count()):
        return jsonify(error=f"ID number {no} is already used by another account."), 409

    old_profile = u.student if u.userRole == "S" else u.lecturer
    old = {"userRole": u.userRole,
           "no": (old_profile.studNo if u.userRole == "S" else old_profile.lectNo) if old_profile else None}
    # student/lecturer have a foreign key on (userID, userRole): remove the old row
    # before the role changes, add the new one after.
    if old_profile is not None:
        db.session.delete(old_profile)
        db.session.flush()
    u.userRole = role
    db.session.flush()
    db.session.add(Student(userID=u.userID, studNo=no) if role == "S" else Lecturer(userID=u.userID, lectNo=no))
    temp_reset = bool(u.userMustChangePassword)
    if temp_reset:   # still on the temporary password, which is built from the ID and role
        u.userPasswordHash = generate_password_hash(default_password(no, role))
    audit(user.userID, "CHANGE_ROLE", "user", u.userID, {"old": old, "new": {"userRole": role, "no": no}})
    db.session.commit()
    return jsonify(ok=True, tempPasswordReset=temp_reset)


# Hashing a password is slow on purpose (about 0.3 s each) and is nearly all of an import's
# time. It releases the GIL, so one thread per processor core shortens the wait.
HASH_WORKERS = min(4, os.cpu_count() or 1)
_hash_sec = None


HASH_SHARE = 95   # percent of an import's time spent hashing; saving the accounts is the rest


def _hash_passwords(passwords: list[str], note=steps.silent) -> list[str]:
    """Hashes in the same order as the passwords. Notes progress about 20 times."""
    out, n = [], len(passwords)
    every = max(1, n // 20)
    with ThreadPoolExecutor(HASH_WORKERS) as pool:
        for h in pool.map(generate_password_hash, passwords):
            out.append(h)
            if len(out) % every == 0 or len(out) == n:
                note(f"{len(out)} of {n} passwords secured", pct=HASH_SHARE * len(out) // n)
    return out


@bp.get("/api/steps/<key>")
@role_required("A")
def read_steps(user, key):
    """Process log of a slow job, from line number ?after= on."""
    lines = steps.read(key, max(0, request.args.get("after", 0, type=int)))
    return jsonify(found=lines is not None, lines=lines or [])


def _import_estimate(n: int) -> int:
    """Roughly how many seconds creating n accounts takes on this machine (one hash is
    timed the first time). Shown to the admin while they wait."""
    global _hash_sec
    if not n:
        return 0
    if _hash_sec is None:
        start = time.perf_counter()
        generate_password_hash("timing only")
        _hash_sec = time.perf_counter() - start
    return math.ceil(math.ceil(n / HASH_WORKERS) * _hash_sec * 1.2 + n * 0.07)  # 0.07 s: measured overhead per account


USER_KEYS = {"email": "email", "fullname": "name", "role": "role", "studno": "studNo", "lectno": "lectNo"}
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _analyze_accounts(header, rows):
    out = {"rows": [], "reasons": [], "rejected": 0, "error": None}
    cols = [USER_KEYS.get(norm_key(h)) for h in header]
    if any(k not in cols for k in ("email", "name", "role")) or ("studNo" not in cols and "lectNo" not in cols):
        out["error"] = "Required columns: email, fullName, role, and studNo and/or lectNo."
        return out
    emails = {e.lower() for (e,) in db.session.query(User.userEmail)}
    nos = {n for (n,) in db.session.query(Student.studNo)} | {n for (n,) in db.session.query(Lecturer.lectNo)}
    for idx, r in enumerate(rows):
        rec = {c: (r[i].strip() if i < len(r) else "") for i, c in enumerate(cols) if c}
        email, n = rec.get("email", "").lower(), idx + 2

        def reject(why):
            out["rejected"] += 1
            out["reasons"].append(f"Row {n}{' (' + email + ')' if email else ''}: {why}")

        role = rec.get("role", "").upper()
        no = rec.get("studNo" if role == "S" else "lectNo", "")
        if not EMAIL_RE.match(email) or len(email) > 254: reject("invalid email"); continue
        if not rec.get("name"): reject("full name is blank"); continue
        if len(rec["name"]) > 100: reject("full name is longer than 100 characters"); continue
        if role not in ("S", "L"): reject("role must be S or L"); continue
        if not no: reject("studNo is blank" if role == "S" else "lectNo is blank"); continue
        if len(no) > 20: reject("ID number is longer than 20 characters"); continue
        if email in emails: reject("email already exists"); continue
        if no in nos: reject(("studNo " if role == "S" else "lectNo ") + "already exists"); continue
        emails.add(email); nos.add(no)
        out["rows"].append({"email": email, "name": rec["name"], "role": role, "no": no})
    return out


@bp.post("/api/users/import")
@role_required("A")
def import_users(user):
    """Body: {"fileName", "text", "commit", "steps"}. Preview first, then commit.
    steps: key of the process log to write while the accounts are created."""
    data = request.get_json(force=True)
    res = _analyze_accounts(*parse_csv_text(data.get("text") or ""))
    preview = {"new": len(res["rows"]), "rejected": res["rejected"],
               "reasons": res["reasons"][:50], "error": res["error"]}
    if res["error"] or not data.get("commit"):
        return jsonify({**preview, "estimateSec": _import_estimate(len(res["rows"]))})
    n = len(res["rows"])
    with steps.logging(data.get("steps"), expected=()) as note:
        note(f"File checked: {n} new, {res['rejected']} rejected", pct=0)
        note(f"Securing {n} temporary password{'' if n == 1 else 's'}, {HASH_WORKERS} at a time…")
        hashes = _hash_passwords([default_password(r["no"], r["role"]) for r in res["rows"]], note)
        note("Adding the accounts to the database…")
        for i, (r, pw_hash) in enumerate(zip(res["rows"], hashes), start=1):
            u = User(userEmail=r["email"], userFullName=r["name"], userRole=r["role"],
                     userPasswordHash=pw_hash,
                     userMustChangePassword=True, userIsActive=True)
            db.session.add(u)
            db.session.flush()
            db.session.add(Student(userID=u.userID, studNo=r["no"]) if r["role"] == "S"
                           else Lecturer(userID=u.userID, lectNo=r["no"]))
            if i % max(1, n // 10) == 0:
                note(pct=HASH_SHARE + (99 - HASH_SHARE) * i // n)
        audit(user.userID, "IMPORT_ACCOUNTS", "user", None,
              {"fileName": data.get("fileName"), "rowsAccepted": len(res["rows"]), "rowsRejected": res["rejected"]})
        db.session.commit()
        note(f"Done: {n} account{'' if n == 1 else 's'} saved", pct=100)
    return jsonify({**preview, "committed": len(res["rows"])})


# ---------------------------------------------------------------- subjects
SUB_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,19}$")


def _subject_usage(sub_id: int) -> dict:
    """What hangs off a subject; decides what may still change or be deleted."""
    marks = (db.session.query(func.count()).select_from(CarryMark)
             .join(SubjectOffering, SubjectOffering.offerID == CarryMark.offerID)
             .filter(SubjectOffering.subID == sub_id).scalar())
    return {"offerings": SubjectOffering.query.filter_by(subID=sub_id).count(),
            "datasets": Dataset.query.filter_by(subID=sub_id).count(),
            "models": MlModel.query.filter_by(subID=sub_id).count(),
            "marks": marks}


def _slots_lock_reason(u: dict) -> str | None:
    """Same rule as trigger trg_subject_slots_lock in schema.sql."""
    if u["models"]:
        return "a model has been trained for this subject"
    if u["marks"]:
        return "carry marks have been entered for this subject"
    return None


def _subject_json(s: Subject, ready: int = 0) -> dict:
    u = _subject_usage(s.subID)
    lock = _slots_lock_reason(u)
    return {"subID": s.subID, "code": s.subCode, "name": s.subName, "slots": s.subNumSlots, "assessType": s.subAssessType,
            "max": [float(v) for v in slot_max_map(s).values()], "finalMax": float(s.subFinalMax),
            "finalLocked": _final_marks_count(s.subID) > 0, "readyToHarvest": ready,
            "usage": u, "slotsLocked": lock is not None, "slotsLockReason": lock,
            "deletable": not (u["offerings"] or u["datasets"] or u["models"])}


@bp.get("/api/subjects")
@role_required("A")
def subjects(user):
    ready = dict(db.session.query(SubjectOffering.subID, func.count())
                 .join(Enrollment, Enrollment.offerID == SubjectOffering.offerID)
                 .filter(Enrollment.enrFinalMark.isnot(None), Enrollment.harvestedDsID.is_(None),
                         Enrollment.carry_marks.any(CarryMark.cmSlot == 1),
                         Enrollment.carry_marks.any(CarryMark.cmSlot == 2))  # same rule as harvest()
                 .group_by(SubjectOffering.subID).all())
    return jsonify([_subject_json(s, ready.get(s.subID, 0))
                    for s in Subject.query.order_by(Subject.subCode).all()])


def _clean_subject_fields(data: dict, sub: Subject | None):
    """Validate code, name, numSlots, assessType from the form.
    Returns (code, name, slots, assess) or raises RecordError."""
    code = (data.get("code") or "").strip().upper()
    name = (data.get("name") or "").strip()
    if not SUB_CODE_RE.match(code):
        raise RecordError("Subject code must be 1-20 characters (letters, digits, space, - _ . /).")
    if not name or len(name) > 150:
        raise RecordError("Subject name must be 1-150 characters.")
    clash = Subject.query.filter(func.upper(Subject.subCode) == code).first()
    if clash and (sub is None or clash.subID != sub.subID):
        raise RecordError(f"Subject code {code} already exists.")
    # Training needs two carry marks. A subject made with one before this rule may keep it.
    keeps_one = sub is not None and sub.subNumSlots == 1
    try:
        slots = int(data.get("numSlots"))
    except (TypeError, ValueError):
        raise RecordError("Number of carry marks must be 2 to 5.")
    if not MIN_TRAIN_SLOTS <= slots <= 5 and not (keeps_one and slots == 1):
        raise RecordError("Number of carry marks must be 2 to 5.")
    assess = (data.get("assessType") or (sub.subAssessType if sub else "E")).upper()
    if assess not in ("E", "C"):
        raise RecordError("Assessment must be E (final exam + coursework) or C (coursework only).")
    return code, name, slots, assess


def _dataset_max_cm(sub_id: int) -> dict[int, int]:
    """dsID -> highest CM slot that holds data in that dataset."""
    out = {}
    for d in Dataset.query.filter_by(subID=sub_id).all():
        hi = 0
        for k, col in enumerate([DatasetRecord.recCm2, DatasetRecord.recCm3, DatasetRecord.recCm4,
                                 DatasetRecord.recCm5], start=2):
            if db.session.query(DatasetRecord.recNo).filter(DatasetRecord.dsID == d.dsID, col.isnot(None)).first():
                hi = k
        out[d.dsID] = hi or 1
    return out


@bp.post("/api/subjects")
@role_required("A")
def create_subject(user):
    """Body: {"code", "name", "numSlots", "slotMax": [optional, one per slot]}."""
    data = request.get_json(force=True) or {}
    try:
        code, name, slots, assess = _clean_subject_fields(data, None)
        fmax = _clean_final_max(data.get("finalMax")) if data.get("finalMax") is not None else Decimal("100")
        sub = Subject(subCode=code, subName=name, subNumSlots=slots, subAssessType=assess, subFinalMax=fmax)
        db.session.add(sub)
        db.session.flush()
        caps = _upload_caps(sub, data.get("slotMax")) if data.get("slotMax") is not None else {}
    except RecordError as err:
        db.session.rollback()
        return jsonify(error=str(err)), 400
    current = {p["slot"]: p for p in _slots_payload(sub)}
    _write_slot_maxes(sub, {k: v for k, v in caps.items() if v != DEFAULT_SLOT_MAX}, current, user,
                      source="subject created")
    audit(user.userID, "CREATE_SUBJECT", "subject", sub.subID,
          {"subCode": code, "subName": name, "subNumSlots": slots, "subAssessType": assess,
           "subFinalMax": float(fmax)})
    db.session.commit()
    return jsonify(_subject_json(sub)), 201


@bp.patch("/api/subjects/<int:sub_id>")
@role_required("A")
def update_subject(user, sub_id):
    """Body: {"code", "name", "numSlots", "slotMax": [optional]}.
    The number of slots can change only while the subject has no carry marks
    and no model (schema rule). Fewer slots also needs every dataset of the
    subject to fit; otherwise the admin deletes those datasets first. If a slot's
    meaning changes after marks or a model exist, create a new subject instead."""
    sub = db.session.get(Subject, sub_id) or abort(404)
    data = request.get_json(force=True) or {}
    old = {"subCode": sub.subCode, "subName": sub.subName, "subNumSlots": sub.subNumSlots,
           "subAssessType": sub.subAssessType, "subFinalMax": float(sub.subFinalMax)}
    try:
        code, name, slots, assess = _clean_subject_fields(data, sub)
        fmax = _clean_final_max(data["finalMax"]) if data.get("finalMax") is not None else Decimal(sub.subFinalMax)
    except RecordError as err:
        return jsonify(error=str(err)), 400
    if fmax != Decimal(sub.subFinalMax) and _final_marks_count(sub_id):
        return jsonify(error=FINAL_LOCKED), 409
    if slots != sub.subNumSlots:
        reason = _slots_lock_reason(_subject_usage(sub_id))
        if reason:
            return jsonify(error=f"The number of carry marks is locked because {reason}. "
                                 "Create a new subject for the new structure."), 409
        if slots < sub.subNumSlots:
            too_big = [d for d, hi in _dataset_max_cm(sub_id).items() if hi > slots]
            if too_big:
                names = [db.session.get(Dataset, d).dsFileName or f"Harvest #{d}" for d in too_big]
                return jsonify(error=f"These datasets have carry marks beyond CM{slots}: {', '.join(names)}. "
                                     "Delete them first, or keep the current number of slots."), 409
            SubjectSlot.query.filter(SubjectSlot.subID == sub_id, SubjectSlot.cmSlot > slots) \
                .delete(synchronize_session=False)
    sub.subCode, sub.subName, sub.subNumSlots, sub.subAssessType = code, name, slots, assess
    sub.subFinalMax = fmax
    sub._emse_slot_max = None
    db.session.flush()
    if data.get("slotMax") is not None:
        try:
            caps = _upload_caps(sub, data["slotMax"])
        except RecordError as err:
            db.session.rollback()
            return jsonify(error=str(err)), 400
        current = {p["slot"]: p for p in _slots_payload(sub)}
        changes = {}
        for k, v in caps.items():
            if v != Decimal(str(current[k]["max"])):
                if current[k]["locked"]:
                    db.session.rollback()
                    return jsonify(error=f"CM{k} already has carry marks, so its maximum is locked."), 409
                changes[k] = v
        _write_slot_maxes(sub, changes, current, user, source="subject edited")
    new = {"subCode": code, "subName": name, "subNumSlots": slots, "subAssessType": assess,
           "subFinalMax": float(fmax)}
    if new != old:
        audit(user.userID, "EDIT_SUBJECT", "subject", sub.subID,
              {k: {"old": old[k], "new": new[k]} for k in new if new[k] != old[k]})
    db.session.commit()
    return jsonify(_subject_json(sub))


@bp.delete("/api/subjects/<int:sub_id>")
@role_required("A")
def delete_subject(user, sub_id):
    """Only an unused subject (no offerings, datasets or models) can be deleted,
    e.g. one created by mistake. Anything with history is kept."""
    sub = db.session.get(Subject, sub_id) or abort(404)
    u = _subject_usage(sub_id)
    if u["offerings"] or u["datasets"] or u["models"]:
        parts = [f"{n} {k if n != 1 else k[:-1]}" for k, n in u.items() if n and k != "marks"]
        return jsonify(error=f"{sub.subCode} still has {', '.join(parts)}. Only an unused subject can be deleted."), 409
    SubjectSlot.query.filter_by(subID=sub_id).delete(synchronize_session=False)
    audit(user.userID, "DELETE_SUBJECT", "subject", sub_id,
          {"subCode": sub.subCode, "subName": sub.subName, "subNumSlots": sub.subNumSlots})
    db.session.delete(sub)
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- offerings
def _offering_json(o: SubjectOffering, students: int | None = None) -> dict:
    lect = db.session.get(User, o.lectUserID) if o.lectUserID is not None else None
    if students is None:
        students = Enrollment.query.filter_by(offerID=o.offerID).count()
    return {"offerID": o.offerID, "subID": o.subID, "code": o.subject.subCode, "name": o.subject.subName,
            "semester": o.offerSemester, "group": o.offerGroup, "lectUserID": o.lectUserID,
            "lecturer": lect.userFullName if lect else None,
            "lectNo": lect.lecturer.lectNo if lect and lect.lecturer else None,
            "lecturerActive": bool(lect and lect.userIsActive), "students": students,
            "closedAt": o.offerClosedAt.isoformat() if o.offerClosedAt else None}


def _clean_offering(data: dict, off: SubjectOffering | None):
    """-> (subID, lectUserID or None, semester, group) or raises RecordError.
    lectUserID empty/null = leave the class open for a lecturer to claim."""
    semester = (data.get("semester") or "").strip()
    group = (data.get("group") or "").strip().upper()
    if not semester or len(semester) > 20:
        raise RecordError("Semester must be 1-20 characters, e.g. 2026/2027-1.")
    if not group or len(group) > 20:
        raise RecordError("Class group must be 1-20 characters, e.g. CS2405A.")
    sub_id = off.subID if off else data.get("subID")
    sub = db.session.get(Subject, int(sub_id or 0))
    if sub is None:
        raise RecordError("Choose a subject.")
    lect_id = data.get("lectUserID") or None
    if lect_id is not None:
        lect = db.session.get(User, int(lect_id))
        if lect is None or lect.userRole != "L" or lect.lecturer is None:
            raise RecordError("Choose a lecturer.")
        if not lect.userIsActive:
            raise RecordError(f"{lect.userFullName}'s account is disabled.")
        lect_id = lect.userID
    clash = SubjectOffering.query.filter_by(subID=sub.subID, offerSemester=semester, offerGroup=group).first()
    if clash and (off is None or clash.offerID != off.offerID):
        raise RecordError(f"{sub.subCode} group {group} already exists in {semester}.")
    return sub.subID, lect_id, semester, group


@bp.get("/api/offerings")
@role_required("A")
def offerings(user):
    counts = dict(db.session.query(Enrollment.offerID, func.count()).group_by(Enrollment.offerID).all())
    offs = (SubjectOffering.query.join(Subject)
            .order_by(SubjectOffering.offerSemester.desc(), Subject.subCode, SubjectOffering.offerGroup).all())
    lecturers = [{"userID": u.userID, "name": u.userFullName, "lectNo": u.lecturer.lectNo}
                 for u in User.query.filter_by(userRole="L", userIsActive=True).order_by(User.userFullName)
                 if u.lecturer]
    return jsonify(offerings=[_offering_json(o, counts.get(o.offerID, 0)) for o in offs], lecturers=lecturers)


@bp.post("/api/offerings")
@role_required("A")
def create_offering(user):
    """Body: {"subID", "semester", "group", "lectUserID" (optional: null = open to claim)}."""
    try:
        sub_id, lect_id, semester, group = _clean_offering(request.get_json(force=True) or {}, None)
    except RecordError as err:
        return jsonify(error=str(err)), 400
    o = SubjectOffering(subID=sub_id, lectUserID=lect_id, offerSemester=semester, offerGroup=group)
    db.session.add(o)
    db.session.flush()
    audit(user.userID, "CREATE_OFFERING", "subject_offering", o.offerID,
          {"subID": sub_id, "lectUserID": lect_id, "offerSemester": semester, "offerGroup": group})
    db.session.commit()
    return jsonify(_offering_json(o, 0)), 201


@bp.patch("/api/offerings/<int:offer_id>")
@role_required("A")
def update_offering(user, offer_id):
    """Body: {"semester", "group", "lectUserID"}. Reassigning to another lecturer is
    always allowed (the class keeps its marks and predictions). Making a class
    unassigned again is allowed only while it has no students. The subject cannot
    change: enrolled students' carry marks belong to that subject's slots."""
    o = db.session.get(SubjectOffering, offer_id) or abort(404)
    try:
        _, lect_id, semester, group = _clean_offering(request.get_json(force=True) or {}, o)
    except RecordError as err:
        return jsonify(error=str(err)), 400
    if lect_id is None and o.lectUserID is not None and Enrollment.query.filter_by(offerID=offer_id).count():
        return jsonify(error="This class has students, so it needs a lecturer. Reassign it to another lecturer instead."), 409
    old = {"lectUserID": o.lectUserID, "offerSemester": o.offerSemester, "offerGroup": o.offerGroup}
    new = {"lectUserID": lect_id, "offerSemester": semester, "offerGroup": group}
    if new != old:
        o.lectUserID, o.offerSemester, o.offerGroup = lect_id, semester, group
        audit(user.userID, "EDIT_OFFERING", "subject_offering", o.offerID,
              {k: {"old": old[k], "new": new[k]} for k in new if new[k] != old[k]})
    db.session.commit()
    return jsonify(_offering_json(o))


@bp.post("/api/offerings/<int:offer_id>/close")
@role_required("A")
def close_offering_admin(user, offer_id):
    from ..services import close_offering
    o = db.session.get(SubjectOffering, offer_id) or abort(404)
    err = close_offering(o, user.userID)
    if err:
        return jsonify(error=err), 409
    db.session.commit()
    return jsonify(_offering_json(o))


@bp.post("/api/offerings/<int:offer_id>/reopen")
@role_required("A")
def reopen_offering(user, offer_id):
    """Admin only: make a closed class editable again (e.g. a final mark was wrong)."""
    o = db.session.get(SubjectOffering, offer_id) or abort(404)
    if o.offerClosedAt is None:
        return jsonify(error="This class is already open."), 409
    audit(user.userID, "REOPEN_OFFERING", "subject_offering", o.offerID,
          {"closedAt": o.offerClosedAt.isoformat()})
    o.offerClosedAt = None
    db.session.commit()
    return jsonify(_offering_json(o))


@bp.delete("/api/offerings/<int:offer_id>")
@role_required("A")
def delete_offering(user, offer_id):
    """Only an offering with no enrolled students (enrollments hold marks and predictions)."""
    o = db.session.get(SubjectOffering, offer_id) or abort(404)
    n = Enrollment.query.filter_by(offerID=offer_id).count()
    if n:
        return jsonify(error=f"{o.subject.subCode} {o.offerGroup} ({o.offerSemester}) has {n} enrolled student{'s' if n != 1 else ''}. "
                             "Only an empty class can be deleted; reassign the lecturer instead."), 409
    audit(user.userID, "DELETE_OFFERING", "subject_offering", offer_id,
          {"subID": o.subID, "lectUserID": o.lectUserID, "offerSemester": o.offerSemester, "offerGroup": o.offerGroup})
    db.session.delete(o)
    db.session.commit()
    return jsonify(ok=True)


# ---------------------------------------------------------------- datasets
def _trial_model_ids() -> set[int]:
    """Models from Auto-tune or "Train with these values" that were never applied.
    They have never served a prediction, so they do not freeze their datasets."""
    ids = set()
    for j in TuningJob.query.filter(TuningJob.jobState != "applied"):
        ids.update(i for i in (j.xgbModelID, j.rfModelID) if i)
    return ids


def _trained_on(m: MlModel) -> set[int]:
    """ml_model.dsID records one dataset (the newest), but training uses all of a
    subject's datasets, so the full list comes from meta.json (dataset_ids)."""
    return {m.dsID, *(_meta_for(m).get("dataset_ids") or [])}


def _datasets_used_by_models() -> set[int]:
    """Every dataset a model that was put into use (made active by Retrain or
    Apply, now or earlier) was trained on. Such datasets are frozen as evidence."""
    trial, used = _trial_model_ids(), set()
    for m in MlModel.query.all():
        if m.modelID in trial and not m.modelIsActive:
            continue
        used |= _trained_on(m)
    return used


@bp.get("/api/datasets")
@role_required("A")
def datasets(user):
    used = _datasets_used_by_models()
    trial_ids = _trial_model_ids()
    on_trials = set().union(*(_trained_on(m) for m in MlModel.query.filter(MlModel.modelID.in_(trial_ids))))
    return jsonify([{"id": d.dsID, "subID": d.subID, "sub": db.session.get(Subject, d.subID).subCode,
                     "source": d.dsSource, "file": d.dsFileName, "rows": d.dsRowCount,
                     "at": d.dsCreatedAt.isoformat() if d.dsCreatedAt else None,
                     "usedByModel": d.dsID in used, "trialModels": d.dsID in on_trials,
                     "retired": d.dsIsRetired}
                    for d in Dataset.query.order_by(Dataset.dsID.desc()).all()])


@bp.post("/api/datasets/<int:ds_id>/retire")
@role_required("A")
def retire_dataset(user, ds_id):
    """Body: {"retired": true|false}. A retired dataset stays in the database (the
    models trained on it still point at it) but the next training leaves it out.
    The active model keeps serving until the subject is retrained."""
    d = db.session.get(Dataset, ds_id) or abort(404)
    retired = bool((request.get_json(silent=True) or {}).get("retired", True))
    if d.dsIsRetired == retired:
        return jsonify(ok=True, retired=retired)
    d.dsIsRetired = retired
    audit(user.userID, "RETIRE_DATASET" if retired else "RESTORE_DATASET", "dataset", ds_id,
          {"subID": d.subID, "source": d.dsSource, "fileName": d.dsFileName, "rows": d.dsRowCount})
    db.session.commit()
    tuning.discard_pending(d.subID, tuning.DATASETS_CHANGED)
    return jsonify(ok=True, retired=retired)


@bp.delete("/api/datasets/<int:ds_id>")
@role_required("A")
def delete_dataset(user, ds_id):
    """A dataset can be deleted until a model trained on it is put into use (Retrain
    or Apply); then it is frozen. Unapplied trial models trained on it are deleted
    with it (rows and files; the empty version folder stays so the number is not
    reused). Deleting a harvest frees its enrollments for a later harvest."""
    d = db.session.get(Dataset, ds_id) or abort(404)
    if ds_id in _datasets_used_by_models():
        return jsonify(error="A model was trained on this dataset, so it is frozen and kept as the model's evidence."), 409
    trials = [m for m in MlModel.query.filter(MlModel.modelID.in_(_trial_model_ids())).all()
              if ds_id in _trained_on(m)]
    trial_ids = [m.modelID for m in trials]
    folders = {Path(current_app.config["ARTIFACT_ROOT"]) / Path(m.modelArtifactPath).parent for m in trials}
    if trial_ids:
        TuningJob.query.filter(TuningJob.xgbModelID.in_(trial_ids)).update(
            {"xgbModelID": None}, synchronize_session=False)
        TuningJob.query.filter(TuningJob.rfModelID.in_(trial_ids)).update(
            {"rfModelID": None}, synchronize_session=False)
        MlModel.query.filter(MlModel.modelID.in_(trial_ids)).delete(synchronize_session=False)
        db.session.flush()  # before the records: the freeze triggers look for models on this dataset
    freed = Enrollment.query.filter_by(harvestedDsID=ds_id).update({"harvestedDsID": None})
    DatasetRecord.query.filter_by(dsID=ds_id).delete(synchronize_session=False)
    audit(user.userID, "DELETE_DATASET", "dataset", ds_id,
          {"subID": d.subID, "source": d.dsSource, "fileName": d.dsFileName, "rows": d.dsRowCount,
           "enrollmentsFreed": freed,
           "trialModelsRemoved": sorted({m.modelVersion for m in trials})})
    sub_id = d.subID
    db.session.delete(d)
    db.session.commit()
    for folder in folders:  # files only after the database change is safe
        for f in folder.glob("*"):
            if f.is_file():
                f.unlink()
        if folder.is_dir():
            (folder / "DELETED.txt").write_text(
                f"Unapplied trial model removed with dataset {ds_id}. Folder kept so the version number is not reused.\n")
    tuning.discard_pending(sub_id, tuning.DATASETS_CHANGED)
    return jsonify(ok=True, enrollmentsFreed=freed)


DS_KEYS = {"cm1": "cm1", "cm2": "cm2", "cm3": "cm3", "cm4": "cm4", "cm5": "cm5", "absences": "absences",
           "studytime": "studyTime", "pastfailures": "pastFailures", "activities": "activities",
           "engagement": "activities",  # old name, still accepted
           "finalmark": "finalMark"}
DS_IDENTIFYING = {"studno", "name", "fullname", "email", "matric", "matricno", "lectno"}


FINAL_LOCKED = "The final mark maximum is locked because final marks have been entered."


def _clean_final_max(raw) -> Decimal:
    """Final mark maximum from a form or request: above 0, at most 999.99, 2 decimals."""
    try:
        d = Decimal(str(raw).strip())
    except InvalidOperation:
        raise RecordError("Final mark maximum must be a number.")
    if not d.is_finite() or d <= 0 or d > Decimal("999.99") or d != d.quantize(Decimal("0.01")):
        raise RecordError("Final mark maximum must be above 0 and at most 999.99 (max 2 decimals).")
    return d


def _final_marks_count(sub_id: int) -> int:
    """Final marks lecturers have entered for the subject (these lock its maximum)."""
    return (Enrollment.query.join(SubjectOffering)
            .filter(SubjectOffering.subID == sub_id, Enrollment.enrFinalMark.isnot(None)).count())


def _upload_caps(sub, raw):
    """Per-slot maximum the admin states for this CSV, e.g. [20, 20, 50, 100].
    Missing -> the subject's own slot maxima. Returns {slot: Decimal} or raises RecordError."""
    if raw is None:
        return dict(slot_max_map(sub))
    if not isinstance(raw, list) or len(raw) != sub.subNumSlots:
        raise RecordError(f"Give one maximum per carry-mark slot ({sub.subNumSlots}).")
    caps = {}
    for k, v in enumerate(raw, start=1):
        try:
            d = Decimal(str(v).strip())
        except InvalidOperation:
            raise RecordError(f"CM{k} maximum must be a number.")
        if not d.is_finite() or d <= 0 or d > 100 or d != d.quantize(Decimal("0.01")):
            raise RecordError(f"CM{k} maximum must be above 0 and at most 100 (max 2 decimals).")
        caps[k] = d
    return caps


def _analyze_dataset(sub, header, rows, caps, final_cap):
    out = {"records": [], "good": 0, "bad": 0, "reasons": [], "error": None}
    keys = [norm_key(h) for h in header]
    ident = [h for h, k in zip(header, keys) if k in DS_IDENTIFYING]
    if ident:
        out["error"] = f"Remove identifying columns before uploading: {', '.join(ident)}. Datasets must be de-identified."
        return out
    cols = [DS_KEYS.get(k) for k in keys]
    if not {"cm1", "cm2", "finalMark"} <= set(cols):
        out["error"] = "Required columns: cm1, cm2 and finalMark. Training needs at least two carry marks."
        return out
    too_many = [c for c in cols if c and c.startswith("cm") and int(c[2]) > sub.subNumSlots]
    if too_many:
        out["error"] = f"{sub.subCode} has {sub.subNumSlots} carry-mark slots; remove {', '.join(too_many)}."
        return out
    for idx, r in enumerate(rows):
        rec = {c: (r[i].strip() if i < len(r) else "") for i, c in enumerate(cols) if c}
        try:
            vals = {k: parse_value(k, v, cm_caps=caps, final_cap=final_cap) for k, v in rec.items()}
            if vals.get("cm1") is None:
                raise RecordError("cm1 is required")
            if vals.get("cm2") is None:
                raise RecordError("cm2 is required (training needs at least two carry marks)")
            if vals.get("finalMark") is None:
                raise RecordError("finalMark is required")
            for k in range(3, 6):  # dataset rows may have later slots missing, but no gaps
                if vals.get(f"cm{k}") is not None and vals.get(f"cm{k - 1}") is None:
                    raise RecordError(f"cm{k - 1} is blank but cm{k} is filled")
        except RecordError as err:
            out["bad"] += 1
            out["reasons"].append(f"Row {idx + 2}: {err}")
            continue
        # dataset_record is always on the 0-20 scale the model trains on.
        for k in range(1, 6):
            if vals.get(f"cm{k}") is not None:
                vals[f"cm{k}"] = to_scale_20(vals[f"cm{k}"], caps[k])
        vals["finalMark"] = final_to_scale_20(vals["finalMark"], final_cap)  # rounded down: tier kept
        out["good"] += 1
        out["records"].append(vals)
    return out


@bp.post("/api/datasets")
@role_required("A")
def upload_dataset(user):
    """Body: {"subID", "fileName", "text", "slotMax": [..one per slot..],
    "saveAsSubjectMax": false|true, "commit"}.
    saveAsSubjectMax also writes slotMax to the subject's carry-mark slots
    (subject_slot), in the same transaction, for every slot that is not locked;
    locked slots that differ are skipped and reported.
    slotMax is what each CM column in THIS file is out of (defaults to the
    subject's slot maxima). Marks are checked against it and rescaled to 0-20.
    finalMax is what finalMark in THIS file is out of (defaults to the subject's
    final mark maximum); it is converted to 0-20, rounded down. saveAsSubjectMax
    covers it too. Uploading never locks the subject's maximums."""
    data = request.get_json(force=True)
    sub = db.session.get(Subject, int(data.get("subID") or 0)) or abort(404)
    text = data.get("text") or ""
    try:
        caps = _upload_caps(sub, data.get("slotMax"))
        final_cap = (_clean_final_max(data["finalMax"]) if data.get("finalMax") is not None
                     else Decimal(sub.subFinalMax))
    except RecordError as err:
        return jsonify(good=0, bad=0, reasons=[], error=str(err))
    res = _analyze_dataset(sub, *parse_csv_text(text), caps, final_cap)
    preview = {"good": res["good"], "bad": res["bad"], "reasons": res["reasons"][:50], "error": res["error"]}
    if res["error"] or not data.get("commit"):
        return jsonify(preview)
    if not res["good"]:
        return jsonify(error="No valid records to add."), 400
    file_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if Dataset.query.filter_by(subID=sub.subID, dsFileHash=file_hash).first():
        return jsonify(error="This file was already uploaded for this subject."), 409
    name = (data.get("fileName") or "dataset.csv").replace("\\", "/").rsplit("/", 1)[-1][:255]
    ds = Dataset(subID=sub.subID, uploadedBy=user.userID, dsSource="C", dsFileName=name,
                 dsFileHash=file_hash, dsRowCount=res["good"])
    db.session.add(ds)
    db.session.flush()
    for rec_no, v in enumerate(res["records"], start=1):
        db.session.add(DatasetRecord(
            dsID=ds.dsID, recNo=rec_no, recCm1=v["cm1"], recCm2=v.get("cm2"), recCm3=v.get("cm3"),
            recCm4=v.get("cm4"), recCm5=v.get("cm5"), recAbsences=v.get("absences"),
            recStudyTime=v.get("studyTime"), recPastFailures=v.get("pastFailures"),
            recActivities=v.get("activities"), recFinalMark=v["finalMark"]))
    saved, skipped = {}, []
    if data.get("saveAsSubjectMax"):
        current = {p["slot"]: p for p in _slots_payload(sub)}
        for k, v in caps.items():
            if v != Decimal(str(current[k]["max"])):
                if current[k]["locked"]:
                    skipped.append(f"CM{k} (locked: {current[k]['max']:g} kept)")
                else:
                    saved[k] = v
        _write_slot_maxes(sub, saved, current, user, source=f"dataset upload {name}")
        saved = [f"CM{k}" for k in saved]
        if final_cap != Decimal(sub.subFinalMax):
            if _final_marks_count(sub.subID):
                skipped.append(f"Final mark (locked: {float(sub.subFinalMax):g} kept)")
            else:
                _write_final_max(sub, final_cap, user, source=f"dataset upload {name}")
                saved.append("Final mark")
    else:
        saved = []
    audit(user.userID, "UPLOAD_DATASET", "dataset", ds.dsID,
          {"fileName": name, "rowsAccepted": res["good"], "rowsRejected": res["bad"],
           "slotMax": {f"CM{k}": float(v) for k, v in caps.items()}, "finalMax": float(final_cap)})
    db.session.commit()
    tuning.discard_pending(sub.subID, tuning.DATASETS_CHANGED)
    return jsonify({**preview, "dsID": ds.dsID, "slotsSaved": saved, "slotsSkipped": skipped})


@bp.post("/api/subjects/<int:sub_id>/harvest")
@role_required("A")
def run_harvest(user, sub_id):
    db.session.get(Subject, sub_id) or abort(404)
    ds = harvest(sub_id, user.userID)
    if ds is None:
        return jsonify(harvested=0, message="No finished, unharvested records with at least two carry marks (CM1 and CM2) for this subject.")
    tuning.discard_pending(sub_id, tuning.DATASETS_CHANGED)
    return jsonify(harvested=ds.dsRowCount, dsID=ds.dsID)


# ---------------------------------------------------------------- carry-mark slot maxima
def _slots_payload(sub: Subject) -> list[dict]:
    """One entry per slot: its max and whether it is locked (marks already exist in it)."""
    counts = dict(db.session.query(CarryMark.cmSlot, func.count())
                  .join(SubjectOffering, SubjectOffering.offerID == CarryMark.offerID)
                  .filter(SubjectOffering.subID == sub.subID)
                  .group_by(CarryMark.cmSlot).all())
    return [{"slot": k, "max": float(v), "marks": counts.get(k, 0), "locked": counts.get(k, 0) > 0}
            for k, v in slot_max_map(sub).items()]


@bp.get("/api/subjects/<int:sub_id>/slots")
@role_required("A")
def get_slots(user, sub_id):
    sub = db.session.get(Subject, sub_id) or abort(404)
    n = _final_marks_count(sub.subID)
    return jsonify(subject=sub.subCode, slots=_slots_payload(sub),
                   finalMax=float(sub.subFinalMax), finalMarks=n, finalLocked=n > 0)


def _write_final_max(sub, value: Decimal, user, source: str) -> None:
    """Set the subject's final mark maximum and audit it. No commit.
    Callers must already have refused the change when final marks exist."""
    audit(user.userID, "EDIT_FINAL_MAX", "subject", sub.subID,
          {"source": source, "old": float(sub.subFinalMax), "new": float(value)})
    sub.subFinalMax = value


def _write_slot_maxes(sub, changes: dict, current: dict, user, source: str) -> None:
    """Write {slot: Decimal} to subject_slot (20 = no row) and audit it. No commit.
    Callers must already have refused changes to locked slots."""
    for k, v in changes.items():
        row = db.session.get(SubjectSlot, (sub.subID, k))
        if v == DEFAULT_SLOT_MAX:
            if row is not None:
                db.session.delete(row)   # back to the default: no row
        elif row is None:
            db.session.add(SubjectSlot(subID=sub.subID, cmSlot=k, slotMax=v))
        else:
            row.slotMax = v
    if changes:
        audit(user.userID, "EDIT_SLOT_MAX", "subject", sub.subID,
              {"source": source, **{f"CM{k}": {"old": current[k]["max"], "new": float(v)} for k, v in changes.items()}})
    sub._emse_slot_max = None


@bp.put("/api/subjects/<int:sub_id>/slots")
@role_required("A")
def put_slots(user, sub_id):
    """Body: {"max": [20, 20, 50, 100], "finalMax": 100} (one per slot; finalMax
    optional). A slot that already has carry marks is locked: its max cannot
    change, since that would reinterpret the marks already entered. Max must be
    above 0 and at most 100, 2 decimals. The final mark maximum works the same
    way: locked once any final mark exists, above 0 and at most 999.99."""
    sub = db.session.get(Subject, sub_id) or abort(404)
    body = request.get_json(force=True) or {}
    wanted = body.get("max")
    fmax = None
    if body.get("finalMax") is not None:
        try:
            fmax = _clean_final_max(body["finalMax"])
        except RecordError as err:
            return jsonify(error=str(err)), 400
        if fmax == Decimal(sub.subFinalMax):
            fmax = None
        elif _final_marks_count(sub.subID):
            return jsonify(error=FINAL_LOCKED), 409
    if not isinstance(wanted, list) or len(wanted) != sub.subNumSlots:
        return jsonify(error=f"Send one maximum per slot ({sub.subNumSlots})."), 400
    current = {p["slot"]: p for p in _slots_payload(sub)}
    changes = {}
    for k, raw in enumerate(wanted, start=1):
        try:
            v = Decimal(str(raw).strip())
        except InvalidOperation:
            return jsonify(error=f"CM{k} maximum must be a number."), 400
        if not v.is_finite() or v <= 0 or v > 100 or v != v.quantize(Decimal("0.01")):
            return jsonify(error=f"CM{k} maximum must be above 0 and at most 100 (max 2 decimals)."), 400
        if v != Decimal(str(current[k]["max"])):
            if current[k]["locked"]:
                return jsonify(error=f"CM{k} already has {current[k]['marks']} carry mark{'s' if current[k]['marks'] != 1 else ''}, so its maximum is locked."), 409
            changes[k] = v
    _write_slot_maxes(sub, changes, current, user, source="slots page")
    if fmax is not None:
        _write_final_max(sub, fmax, user, source="slots page")
    db.session.commit()
    sub._emse_slot_max = None
    return jsonify(changed=len(changes) + (fmax is not None), slots=_slots_payload(sub),
                   finalMax=float(sub.subFinalMax))


# ---------------------------------------------------------------- models
@bp.get("/api/subjects/<int:sub_id>/models")
@role_required("A")
def models(user, sub_id):
    from ..services import current_test_size

    sub = db.session.get(Subject, sub_id) or abort(404)
    ov = models_overview(sub_id)
    active = next((m for m in ov["xgboost"] if m["active"]), None)
    datasets_used = []
    if active:
        m = db.session.get(MlModel, active["modelID"])
        meta = _meta_for(m)
        ids = meta.get("dataset_ids") or [m.dsID]
        datasets_used = [d.dsFileName or f"Harvest #{d.dsID}" for d in Dataset.query.filter(Dataset.dsID.in_(ids))]
    rf = next((r for r in ov["random_forest"] if active and r["version"] == active["version"]), None)
    if rf is not None:
        rf_row = db.session.get(MlModel, rf["modelID"])
        rf = {**rf, "masked": bool(rf_row.modelParams)}
    return jsonify(subject=sub.subCode, numSlots=sub.subNumSlots, active=active, baseline=rf,
                   datasets=datasets_used, history=ov,
                   testSize=current_test_size(sub, current_app.config["ARTIFACT_ROOT"]),
                   hasDatasets=Dataset.query.filter_by(subID=sub_id, dsIsRetired=False).count() > 0)


def _meta_for(m: MlModel) -> dict:
    from ..services import model_meta
    return model_meta(m, current_app.config["ARTIFACT_ROOT"])


@bp.post("/api/subjects/<int:sub_id>/train")
@role_required("A")
def train(user, sub_id):
    """Retrain on every dataset of the subject that is not retired and activate
    the new XGBoost (plus the RF baseline, except for coursework-only subjects)."""
    from ml.params import clean_test_size
    from ..services import train_subject_model

    sub = db.session.get(Subject, sub_id) or abort(404)
    data = request.get_json(silent=True) or {}
    try:
        test_size = clean_test_size(data.get("testSize"))
    except ValueError as err:
        return jsonify(error=str(err)), 422
    ds_ids = [d.dsID for d in Dataset.query.filter_by(subID=sub_id, dsIsRetired=False).all()]
    if not ds_ids:
        if Dataset.query.filter_by(subID=sub_id).count():
            return jsonify(error="Every dataset of this subject is retired. Restore one or add a new dataset first."), 400
        return jsonify(error="Upload or harvest a dataset for this subject first."), 400
    try:
        with steps.logging(data.get("steps")) as note:
            saved, meta, metrics, x, r = train_subject_model(
                sub, ds_ids, current_app.config["ARTIFACT_ROOT"], note=note, test_size=test_size)
            tuning.discard_pending(sub_id, None)
            audit(user.userID, "TRAIN_MODEL", "subject", sub_id,
                  {"version": saved["version"], "xgbModelID": x.modelID,
                   "rfModelID": r.modelID if r else None, "datasets": ds_ids, "testSize": meta["test_size"]})
            db.session.commit()
            note(f"Version {saved['version']} is now in use")
    except ValueError as err:
        return jsonify(error=f"Training failed: {err}"), 422
    return jsonify(version=saved["version"], cmSlotsTrained=meta["cm_slots_trained"])


# ---------------------------------------------------------------- auto-tune
def _scores(model_id) -> dict:
    """{"CM1": {"accuracy", "macro_f1", "n_rows"}, ...} for one ml_model row."""
    if not model_id:
        return {}
    m = db.session.get(MlModel, model_id)
    out = {}
    for ev in m.evaluations:
        out.setdefault(f"CM{ev.evalCheckpoint}", {"n_rows": ev.evalNRows})[ev.evalMetric] = float(ev.evalValue)
    return dict(sorted(out.items()))


def _pending_json(sub: Subject, job) -> dict | None:
    if job is None:
        return None
    active = tuning.active_xgb(sub.subID)
    active_rf = None
    if active is not None:
        active_rf = MlModel.query.filter_by(subID=sub.subID, modelAlgorithm="R",
                                            modelVersion=active.modelVersion).first()
    old = _meta_for(active) if active else {}
    active_ds = sorted(old.get("dataset_ids") or [active.dsID]) if active else None
    test_size = _meta_for(db.session.get(MlModel, job.xgbModelID)).get("test_size")
    return {
        "jobID": job.jobID, "kind": job.jobKind, "settings": job.jobSettings,
        "new": {"xgb": _scores(job.xgbModelID), "rf": _scores(job.rfModelID)},
        "current": {"xgb": _scores(active.modelID) if active else {},
                    "rf": _scores(active_rf.modelID) if active_rf else {}},
        "differentData": active is not None and active_ds != sorted(job.jobDatasetIDs),
        "testSize": test_size, "differentSplit": active is not None and old.get("test_size", test_size) != test_size,
    }


def _last_note(sub_id: int) -> str | None:
    job = tuning.latest_job(sub_id)
    if job is None:
        return None
    if job.jobState == "discarded" and job.jobNote == tuning.DATASETS_CHANGED:
        return tuning.DISCARD_MSG
    if job.jobState in ("failed", "interrupted"):
        return job.jobError or "Auto-tune failed."
    return None


@bp.get("/api/subjects/<int:sub_id>/tuning")
@role_required("A")
def tuning_status(user, sub_id):
    from ml.params import RANGES, SUGGESTIONS
    from ml.tune import tune_allowed
    from ..services import current_settings, dataset_frame

    sub = db.session.get(Subject, sub_id) or abort(404)
    coursework_only = sub.subAssessType == "C"
    running = tuning.running_job()
    ds_ids = tuning._active_ds_ids(sub_id)
    if not ds_ids:
        allowed, why = False, "Upload or harvest a dataset for this subject first."
    else:
        allowed, why = tune_allowed(dataset_frame(ds_ids), sub.subNumSlots, coursework_only)
    level = tuning.get_level()
    return jsonify(
        current=current_settings(sub), ranges=RANGES, suggestions=SUGGESTIONS,
        withRf=not coursework_only, level=level,
        estimateSec=tuning.estimate_seconds(level, coursework_only, sub_id),
        autoAllowed=allowed, autoBlockedReason=why,
        running=None if running is None else {
            "jobID": running.jobID, "subID": running.subID,
            "subCode": db.session.get(Subject, running.subID).subCode,
            "done": running.jobProgressDone, "total": running.jobProgressTotal, "kind": running.jobKind,
            "leftSec": tuning.seconds_left(running)},
        pending=_pending_json(sub, tuning.pending_job(sub_id)),
        lastNote=_last_note(sub_id),
    )


@bp.post("/api/subjects/<int:sub_id>/auto-tune")
@role_required("A")
def auto_tune(user, sub_id):
    from ml.params import clean_test_size
    sub = db.session.get(Subject, sub_id) or abort(404)
    try:
        job = tuning.start_auto_tune(sub, user, clean_test_size((request.get_json(silent=True) or {}).get("testSize")))
    except tuning.TuningBusy as err:
        return jsonify(error=str(err)), 409
    except ValueError as err:
        return jsonify(error=str(err)), 422
    return jsonify(jobID=job.jobID), 202


@bp.post("/api/subjects/<int:sub_id>/train-manual")
@role_required("A")
def train_manual(user, sub_id):
    from ml.params import clean_test_size
    sub = db.session.get(Subject, sub_id) or abort(404)
    data = request.get_json(silent=True) or {}
    try:
        with steps.logging(data.get("steps"), (ValueError, tuning.TuningBusy, tuning.TuningConflict)) as note:
            job = tuning.run_manual(sub, data.get("settings"), user, note=note,
                                    test_size=clean_test_size(data.get("testSize")))
            note("Finished. Lecturers are not affected until you click Apply Model")
    except (tuning.TuningBusy, tuning.TuningConflict) as err:
        return jsonify(error=str(err)), 409
    except ValueError as err:
        db.session.rollback()
        return jsonify(error=str(err)), 422
    return jsonify(pending=_pending_json(sub, job))


@bp.post("/api/subjects/<int:sub_id>/apply")
@role_required("A")
def apply_model(user, sub_id):
    db.session.get(Subject, sub_id) or abort(404)
    try:
        job_id = int((request.get_json(silent=True) or {}).get("jobID"))
    except (TypeError, ValueError):
        return jsonify(error="jobID is required."), 400
    try:
        model = tuning.apply(job_id, sub_id, user)
    except tuning.TuningConflict as err:
        return jsonify(error=str(err)), 409
    return jsonify(version=model.modelVersion)


def _level_json() -> dict:
    return {"level": tuning.get_level(), "levels": tuning.LEVELS,
            "estimateSec": {lv: tuning.estimate_seconds(lv, False) for lv in tuning.LEVELS}}


@bp.get("/api/settings/auto-tune-level")
@role_required("A")
def get_tune_level(user):
    return jsonify(_level_json())


@bp.put("/api/settings/auto-tune-level")
@role_required("A")
def put_tune_level(user):
    try:
        tuning.set_level((request.get_json(silent=True) or {}).get("level"), user)
    except ValueError as err:
        return jsonify(error=str(err)), 422
    return jsonify(_level_json())
