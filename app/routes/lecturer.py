# Lecturer pages: marks, CSV upload, predictions and claiming classes.
from flask import Blueprint, abort, jsonify, render_template, request
from sqlalchemy import func

from ..db_models import AuditLog, CarryMark, Enrollment, Prediction, Student, Subject, SubjectOffering, db
from ..ml_models.predictor import PredictionError
from ..records import (ENR_COLUMN, RecordError, check_cm_order, current_cms, norm_key, num,
                       parse_csv_text, parse_value, set_cms, set_final_mark, set_withdrawn, slot_maxes)
from ..services import audit, run_prediction
from .auth import role_required

bp = Blueprint("lecturer", __name__, url_prefix="/lecturer")


def _own_offering(user, offer_id: int) -> SubjectOffering:
    # The lecturer's own class, or 404.
    off = db.session.get(SubjectOffering, offer_id)
    if off is None or off.lectUserID != user.userID:
        abort(404)
    return off


def _own_open_offering(user, offer_id: int) -> SubjectOffering:
    # The lecturer's own class, still open.
    off = _own_offering(user, offer_id)
    if off.offerClosedAt is not None:
        abort(409, description="This class is closed, so it is read-only. An admin can reopen it.")
    return off


def _enrollment(off, user_id) -> Enrollment:
    # A student in this class, or 404.
    e = db.session.get(Enrollment, (user_id, off.offerID))
    if e is None:
        abort(404)
    return e


def _latest_current_pred(user_id, offer_id):
    # The student's latest prediction.
    return (Prediction.query.filter_by(userID=user_id, offerID=offer_id, predIsCurrent=True)
            .order_by(Prediction.predCheckpoint.desc()).first())


def _row(e: Enrollment, slots: int, explain: bool = False) -> dict:
    # One student's record, with the explanation if asked.
    cms = current_cms(e)
    p = _latest_current_pred(e.userID, e.offerID)
    row = {
        "userID": e.userID, "name": e.student.user.userFullName, "matric": e.student.studNo,
        "cm": [num(cms.get(k)) for k in range(1, slots + 1)],
        "absences": e.enrAbsences, "study": e.enrStudyTime, "fail": e.enrPastFailures,
        "act": e.enrActivities, "final": num(e.enrFinalMark), "status": e.enrStatus,
        "predTier": None if p is None else p.predTier,
        "predCheckpoint": None if p is None else p.predCheckpoint,
    }
    if explain:
        row["why"] = None if p is None else {"shap": p.predShap, "inputs": p.predInputsSnapshot}
    return row


def _offering_payload(off: SubjectOffering, key: str) -> dict:
    # Everything the page shows for one class.
    rows = (Enrollment.query.filter_by(offerID=off.offerID).join(Student)
            .order_by(Student.studNo).all())
    last = db.session.query(func.max(Prediction.predCreatedAt)).filter_by(offerID=off.offerID).scalar()
    sub = off.subject
    return {"offerID": off.offerID, "key": key, "code": sub.subCode, "name": sub.subName,
            "semester": off.offerSemester, "group": off.offerGroup, "slots": sub.subNumSlots, "max": slot_maxes(sub),
            "finalMax": float(sub.subFinalMax),
            "lastRun": last.isoformat() if last else None, "assessType": sub.subAssessType,
            "closedAt": off.offerClosedAt.isoformat() if off.offerClosedAt else None,
            "students": [_row(e, sub.subNumSlots, explain=True) for e in rows]}


def _keys(offs):
    # Unique display name for each class.
    base = [f"{o.subject.subCode} {o.offerGroup}" for o in offs]
    return {o.offerID: b if base.count(b) == 1 else f"{b} ({o.offerSemester})" for o, b in zip(offs, base)}


@bp.get("/dashboard")
@role_required("L", allow_must_change=True)
def dashboard(user):
    # Open the lecturer dashboard.
    return render_template("lecturer/dashboard.html")


@bp.get("/api/bootstrap")
@role_required("L")
def bootstrap(user):
    # Load all own classes and recent uploads when the page opens.
    offs = (SubjectOffering.query.filter_by(lectUserID=user.userID)
            .order_by(SubjectOffering.offerSemester.desc(), SubjectOffering.offerID).all())
    keys = _keys(offs)
    uploads = (AuditLog.query.filter_by(userID=user.userID, logAction="UPLOAD_CARRY_MARKS")
               .order_by(AuditLog.logCreatedAt.desc()).limit(50).all())
    return jsonify(
        offerings=[_offering_payload(o, keys[o.offerID]) for o in offs],
        uploads=[{"offerID": int(l.logEntityID), "detail": l.logDetail,
                  "at": l.logCreatedAt.isoformat() if l.logCreatedAt else None} for l in uploads])


@bp.get("/api/offerings/<int:offer_id>")
@role_required("L")
def offering(user, offer_id):
    # Load one class.
    off = _own_offering(user, offer_id)
    keys = _keys(SubjectOffering.query.filter_by(lectUserID=user.userID).all())
    return jsonify(_offering_payload(off, keys[off.offerID]))


@bp.patch("/api/offerings/<int:offer_id>/students/<int:user_id>")
@role_required("L")
def update_record(user, offer_id, user_id):
    # Edit one student's record.
    off = _own_open_offering(user, offer_id)
    e = _enrollment(off, user_id)
    data = request.get_json(force=True)
    sub = off.subject
    old = _row(e, sub.subNumSlots)
    try:
        if "cm" in data:
            cm_list = data["cm"]
            if not isinstance(cm_list, list) or len(cm_list) != sub.subNumSlots:
                raise RecordError(f"expected {sub.subNumSlots} carry marks")
            new = {k: parse_value(f"cm{k}", v, sub) for k, v in enumerate(cm_list, start=1)}
            check_cm_order(new)
            set_cms(e, new)
        for key, col in ENR_COLUMN.items():
            if key in data:
                setattr(e, col, parse_value(key, data[key]))
        # Undo a withdrawal before a new final mark; clear a mark before withdrawing
        if data.get("withdrawn") is False:
            set_withdrawn(e, False)
        if "finalMark" in data:
            set_final_mark(e, parse_value("finalMark", data["finalMark"], sub))
        if data.get("withdrawn") is True:
            set_withdrawn(e, True)
    except RecordError as err:
        db.session.rollback()
        return jsonify(error=str(err)), 400
    audit(user.userID, "EDIT_ENROLLMENT", "enrollment", f"{e.userID}|{e.offerID}",
          {"old": old, "new": data})
    db.session.commit()
    return jsonify(_row(e, sub.subNumSlots))


@bp.delete("/api/offerings/<int:offer_id>/students/<int:user_id>")
@role_required("L")
def remove_student(user, offer_id, user_id):
    # Remove a student who has no marks yet.
    off = _own_open_offering(user, offer_id)
    e = _enrollment(off, user_id)
    if e.carry_marks or e.enrFinalMark is not None:
        return jsonify(error="This student has marks, so they can't be removed. Clear the marks first."), 409
    audit(user.userID, "REMOVE_ENROLLMENT", "enrollment", f"{e.userID}|{e.offerID}",
          {"old": _row(e, off.subject.subNumSlots)})
    # Delete leftover predictions
    Prediction.query.filter_by(userID=e.userID, offerID=e.offerID).delete(synchronize_session=False)
    db.session.delete(e)
    db.session.commit()
    return jsonify(ok=True)


@bp.delete("/api/offerings/<int:offer_id>/students")
@role_required("L")
def remove_all_students(user, offer_id):
    # Empty a class while none of its students has marks.
    off = _own_open_offering(user, offer_id)
    # Locked, so no mark can be saved halfway through
    rows = Enrollment.query.filter_by(offerID=off.offerID).order_by(Enrollment.userID).with_for_update().all()
    marked = {m.userID for m in CarryMark.query.filter_by(offerID=off.offerID).with_for_update()}
    marked |= {e.userID for e in rows if e.enrFinalMark is not None}
    if marked:
        n = len(marked)
        db.session.rollback()
        return jsonify(error=f"{n} student{'s have' if n != 1 else ' has'} marks, so nobody was removed. Clear the marks first."), 409
    if not rows:
        return jsonify(removed=0)
    audit(user.userID, "REMOVE_ALL_ENROLLMENTS", "subject_offering", off.offerID,
          {"old": [{"userID": e.userID, "absences": e.enrAbsences, "study": e.enrStudyTime, "fail": e.enrPastFailures,
                    "act": e.enrActivities, "status": e.enrStatus} for e in rows]})
    # Delete leftover predictions first
    Prediction.query.filter_by(offerID=off.offerID).delete(synchronize_session=False)
    Enrollment.query.filter_by(offerID=off.offerID).delete(synchronize_session=False)
    db.session.commit()
    return jsonify(removed=len(rows))


@bp.put("/api/offerings/<int:offer_id>/carry-marks")
@role_required("L")
def save_marks(user, offer_id):
    # Save the Carry Marks grid, all or nothing.
    off = _own_open_offering(user, offer_id)
    sub = off.subject
    changed = 0
    try:
        for r in request.get_json(force=True).get("rows", []):
            e = _enrollment(off, int(r["userID"]))
            cm_list = r.get("cm") or []
            if len(cm_list) != sub.subNumSlots:
                raise RecordError(f"expected {sub.subNumSlots} carry marks")
            new = {k: parse_value(f"cm{k}", v, sub) for k, v in enumerate(cm_list, start=1)}
            try:
                check_cm_order(new)
            except RecordError as err:
                raise RecordError(f"{e.student.user.userFullName}: {err}")
            old = current_cms(e)
            if any(old.get(k) != v for k, v in new.items()):
                set_cms(e, new)
                audit(user.userID, "EDIT_CARRY_MARKS", "enrollment", f"{e.userID}|{e.offerID}",
                      {"old": {k: num(v) for k, v in old.items()},
                       "new": {k: num(v) for k, v in new.items()}})
                changed += 1
    except RecordError as err:
        db.session.rollback()
        return jsonify(error=str(err)), 400
    db.session.commit()
    return jsonify(changed=changed)


@bp.post("/api/offerings/<int:offer_id>/students/<int:user_id>/predict")
@role_required("L")
def predict(user, offer_id, user_id):
    # Predict one student.
    off = _own_open_offering(user, offer_id)
    e = _enrollment(off, user_id)
    try:
        pred = run_prediction(e, user.userID)
    except PredictionError as err:
        db.session.rollback()
        return jsonify(error=str(err)), 422
    return jsonify(predID=pred.predID, checkpoint=pred.predCheckpoint, tier=pred.predTier)


@bp.post("/api/offerings/<int:offer_id>/predict")
@role_required("L")
def predict_class(user, offer_id):
    # Predict the whole class and list students that can't be predicted.
    off = _own_open_offering(user, offer_id)
    done, skipped = 0, []
    for e in Enrollment.query.filter_by(offerID=off.offerID).all():
        try:
            run_prediction(e, user.userID)
            done += 1
        except PredictionError as err:
            db.session.rollback()
            skipped.append({"name": e.student.user.userFullName, "reason": str(err)})
    return jsonify(predicted=done, skipped=skipped)


# CSV upload
CSV_KEYS = {"studno": "studNo", "cm1": "cm1", "cm2": "cm2", "cm3": "cm3", "cm4": "cm4", "cm5": "cm5",
            "absences": "absences", "studytime": "studyTime", "pastfailures": "pastFailures",
            "activities": "activities", "engagement": "activities", "finalmark": "finalMark",  # engagement: old name
            # Other accepted column names
            "matricno": "studNo", "matricnumber": "studNo", "studentno": "studNo", "studentid": "studNo",
            "carrymark1": "cm1", "carrymark2": "cm2", "carrymark3": "cm3", "carrymark4": "cm4",
            "carrymark5": "cm5", "pastfail": "pastFailures"}


FIELD_LABEL = {"absences": "Absences", "studyTime": "Study time", "pastFailures": "Past failures",
               "activities": "Activities", "finalMark": "Final mark"}


def _shown(v):
    # Format a value for the preview.
    return "—" if v is None else f"{float(v):g}"


def _analyze_upload(off, header, rows, total_sessions):
    # Check an uploaded class list or marks file.
    sub = off.subject
    out = {"rows": [], "counts": {"new": 0, "updated": 0, "unchanged": 0, "rejected": 0},
           "reasons": [], "ignored": [], "error": None,
           "listOnly": False, "newStudents": [], "notInClass": [], "changes": [], "overwritten": 0}
    cols = [CSV_KEYS.get(norm_key(h)) for h in header]
    # Check the columns first
    if "studNo" not in cols:
        out["error"] = "Missing required column: studNo (Matric No also works)."
        return out
    for key in dict.fromkeys(c for c in cols if c):
        same = [h for h, c in zip(header, cols) if c == key]
        if len(same) > 1:   # Refuse duplicate columns
            out["error"] = f"These columns all mean {key}: {', '.join(same)}. Keep only one."
            return out
    out["ignored"] = [h for h, c in zip(header, cols) if not c]
    out["listOnly"] = list_only = {c for c in cols if c} == {"studNo"}
    students = {s.studNo: s for s in Student.query.all()}
    enrolled = {e.userID: e for e in Enrollment.query.filter_by(offerID=off.offerID).all()}
    seen = set()
    # Then check each row
    for idx, r in enumerate(rows):
        raw = {c: (r[i].strip() if i < len(r) else "") for i, c in enumerate(cols) if c}
        no, n = raw.get("studNo", ""), idx + 2

        def reject(why):
            # Count a rejected row and say why.
            out["counts"]["rejected"] += 1
            out["reasons"].append(f"Row {n}{' (' + no + ')' if no else ''}: {why}")

        if not no:
            reject("studNo is blank"); continue
        st = students.get(no)
        if st is None or not st.user.userIsActive:
            reject("no active student account with this studNo (accounts are created by an admin)"); continue
        if no in seen:
            reject("studNo appears twice in this file"); continue
        seen.add(no)
        e = enrolled.get(st.userID)
        who = f"{no} — {st.user.userFullName}"
        # A file with only studNo adds students to the class
        if list_only:
            kind = "unchanged" if e else "new"
            if e is None:
                out["newStudents"].append(who)
            out["counts"][kind] += 1
            out["rows"].append({"student": st, "vals": {}, "kind": kind})
            continue
        if e is None:
            out["notInClass"].append(who)
            reject("not in this class; add them first with a file that has only studNo"); continue
        # Check each value in the row
        vals, bad = {}, None
        for k, v in raw.items():
            if k == "studNo" or v == "":
                continue
            slot = k[2:] if k.startswith("cm") else None
            if slot and int(slot) > sub.subNumSlots:
                bad = f"{k.upper()} is beyond this subject's {sub.subNumSlots} slots"; break
            try:
                vals[k] = parse_value(k, v, sub)
            except RecordError as err:
                bad = f"invalid {k} \"{v}\" ({err})"; break
        if bad:
            reject(bad); continue
        if not vals:
            reject("no values to import"); continue
        if total_sessions and vals.get("absences") is not None and vals["absences"] > total_sessions:
            reject(f"absences exceed total sessions ({total_sessions})"); continue
        # Combine with the saved marks and check their order
        cms = current_cms(e)
        merged = {k: cms.get(k) for k in range(1, sub.subNumSlots + 1)}
        merged.update({int(k[2:]): v for k, v in vals.items() if k.startswith("cm")})
        try:
            check_cm_order(merged)
        except RecordError as err:
            reject(str(err)); continue
        if e.enrStatus == "W" and vals.get("finalMark") is not None:
            reject("student is marked withdrawn; set them back to ongoing before entering a final mark"); continue
        # Compare with what is saved
        cur = {f"cm{k}": v for k, v in cms.items()}
        cur.update({k: getattr(e, col) for k, col in ENR_COLUMN.items()})
        cur["finalMark"] = e.enrFinalMark
        changed = [k for k, v in vals.items() if cur.get(k) != v]
        kind = "updated" if changed else "unchanged"
        if changed:
            out["changes"].append({"who": who, "fields": [
                {"label": FIELD_LABEL.get(k, k.upper()), "old": _shown(cur.get(k)), "new": _shown(vals[k])}
                for k in changed]})
            out["overwritten"] += sum(cur.get(k) is not None for k in changed)
        out["counts"][kind] += 1
        out["rows"].append({"student": st, "vals": vals, "kind": kind})
    return out


@bp.post("/api/offerings/<int:offer_id>/upload")
@role_required("L")
def upload(user, offer_id):
    # Preview, then save, an uploaded CSV.
    off = _own_open_offering(user, offer_id)
    data = request.get_json(force=True)
    header, rows = parse_csv_text(data.get("text") or "")
    res = _analyze_upload(off, header, rows, data.get("totalSessions"))
    preview = {"counts": res["counts"], "reasons": res["reasons"][:50], "ignored": res["ignored"],
               "error": res["error"], "listOnly": res["listOnly"],
               "newStudents": res["newStudents"], "notInClass": res["notInClass"],
               "changes": res["changes"], "overwritten": res["overwritten"]}
    if res["error"] or not data.get("commit"):
        return jsonify(preview)
    # Save every accepted row
    for r in res["rows"]:
        st, vals = r["student"], r["vals"]
        e = db.session.get(Enrollment, (st.userID, off.offerID))
        if e is None:
            e = Enrollment(userID=st.userID, offerID=off.offerID, enrStatus="O")
            db.session.add(e)
        set_cms(e, {int(k[2:]): v for k, v in vals.items() if k.startswith("cm")})
        for k, col in ENR_COLUMN.items():
            if k in vals:
                setattr(e, col, vals[k])
        if "finalMark" in vals:
            set_final_mark(e, vals["finalMark"])
    c = res["counts"]
    accepted = c["new"] + c["updated"] + c["unchanged"]
    file_name = (data.get("fileName") or "upload.csv").replace("\\", "/").rsplit("/", 1)[-1][:255]
    audit(user.userID, "UPLOAD_CARRY_MARKS", "subject_offering", off.offerID,
          {"fileName": file_name, "rowsAccepted": accepted, "rowsRejected": c["rejected"]})
    db.session.commit()
    return jsonify({**preview, "committed": accepted})


@bp.post("/api/offerings/<int:offer_id>/report-exported")
@role_required("L")
def report_exported(user, offer_id):
    # Record in the audit log that a report was exported.
    off = _own_offering(user, offer_id)
    audit(user.userID, "EXPORT_REPORT", "subject_offering", off.offerID,
          {"rows": Enrollment.query.filter_by(offerID=off.offerID).count()})
    db.session.commit()
    return jsonify(ok=True)


# claiming classes
@bp.get("/api/available")
@role_required("L")
def available(user):
    # Classes with no lecturer yet.
    offs = (SubjectOffering.query.filter(SubjectOffering.lectUserID.is_(None)).join(Subject)
            .order_by(SubjectOffering.offerSemester.desc(), Subject.subCode, SubjectOffering.offerGroup).all())
    return jsonify([{"offerID": o.offerID, "code": o.subject.subCode, "name": o.subject.subName,
                     "semester": o.offerSemester, "group": o.offerGroup, "slots": o.subject.subNumSlots}
                    for o in offs])


@bp.post("/api/offerings/<int:offer_id>/claim")
@role_required("L")
def claim(user, offer_id):
    # Claim a class; only one lecturer can succeed.
    off = db.session.get(SubjectOffering, offer_id) or abort(404)
    taken = (SubjectOffering.query.filter(SubjectOffering.offerID == offer_id,
                                          SubjectOffering.lectUserID.is_(None))
             .update({"lectUserID": user.userID}, synchronize_session=False))
    if not taken:
        db.session.rollback()
        return jsonify(error="Someone else has already claimed this class."), 409
    audit(user.userID, "CLAIM_OFFERING", "subject_offering", offer_id,
          {"subID": off.subID, "offerSemester": off.offerSemester, "offerGroup": off.offerGroup})
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/api/offerings/<int:offer_id>/release")
@role_required("L")
def release(user, offer_id):
    # Release a class that has no students.
    off = _own_open_offering(user, offer_id)
    n = Enrollment.query.filter_by(offerID=off.offerID).count()
    if n:
        return jsonify(error=f"This class has {n} student{'s' if n != 1 else ''}, so it can't be released. "
                             "Ask an admin to reassign it."), 409
    off.lectUserID = None
    audit(user.userID, "RELEASE_OFFERING", "subject_offering", off.offerID,
          {"subID": off.subID, "offerSemester": off.offerSemester, "offerGroup": off.offerGroup})
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/api/offerings/<int:offer_id>/close")
@role_required("L")
def close(user, offer_id):
    # Close own class.
    off = _own_open_offering(user, offer_id)
    from ..services import close_offering
    err = close_offering(off, user.userID)
    if err:
        return jsonify(error=err), 409
    db.session.commit()
    return jsonify(ok=True)

