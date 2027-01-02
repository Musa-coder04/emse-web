# Student pages: own marks and predictions.
from flask import Blueprint, jsonify, render_template

from ..db_models import Enrollment, Prediction
from ..records import current_cms, num, slot_maxes
from .auth import role_required

bp = Blueprint("student", __name__, url_prefix="/student")


@bp.get("/dashboard")
@role_required("S", allow_must_change=True)
def dashboard(user):
    # Open the student dashboard.
    return render_template("student/dashboard.html")


@bp.get("/api/subjects")
@role_required("S")
def subjects(user):
    # Own marks and latest prediction for each subject.
    out = []
    for e in Enrollment.query.filter_by(userID=user.userID).all():
        sub = e.offering.subject
        cms = current_cms(e)
        p = (Prediction.query.filter_by(userID=user.userID, offerID=e.offerID, predIsCurrent=True)
             .order_by(Prediction.predCheckpoint.desc()).first())
        out.append({
            "offerID": e.offerID, "code": sub.subCode, "name": sub.subName,
            "semester": e.offering.offerSemester,
            "cm": [num(cms.get(k)) for k in range(1, sub.subNumSlots + 1)], "max": slot_maxes(sub),
            "absences": e.enrAbsences, "study": e.enrStudyTime, "fail": e.enrPastFailures,
            "act": e.enrActivities, "final": num(e.enrFinalMark), "status": e.enrStatus,
            "group": e.offering.offerGroup, "assessType": sub.subAssessType,
            "closed": e.offering.offerClosedAt is not None,
            "prediction": None if p is None else {
                "tier": p.predTier, "checkpoint": p.predCheckpoint, "shap": p.predShap,
                "createdAt": p.predCreatedAt.isoformat() if p.predCreatedAt else None},
        })
    out.sort(key=lambda s: s["code"])
    return jsonify(out)
