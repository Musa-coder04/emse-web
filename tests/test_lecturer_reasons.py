# Class data includes the prediction explanation.
from app.db_models import AuditLog, User, db
from tests.conftest import make_subject
from tests.test_final_max import _class_with_lecturer


def _predicted_class(app, admin_client):
    # Create a class with one predicted student.
    sub_id = make_subject(admin_client)
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/train", json={}).status_code in (200, 201)
    lect, off, e = _class_with_lecturer(app, sub_id)
    url = f"/lecturer/api/offerings/{off.offerID}"
    student = f"{url}/students/{e.userID}"
    assert lect.get(url).json["students"][0]["why"] is None   # nothing predicted yet
    assert lect.patch(student, json={"cm": [8, None], "absences": 6, "studyTime": 1, "pastFailures": 1,
                                     "activities": 0}).status_code == 200
    r = lect.post(f"{student}/predict")
    assert r.status_code == 200, r.json
    return lect, url, student


def test_class_data_explains_each_prediction(app, admin_client):
    # The lecturer gets the SHAP values and inputs of a prediction.
    lect, url, _ = _predicted_class(app, admin_client)
    row = lect.get(url).json["students"][0]
    shap, inputs = row["why"]["shap"], row["why"]["inputs"]
    assert shap["class_index"] == row["predTier"]
    assert len(shap["values"]) == len(shap["feature_names"])
    assert abs(sum(shap["probabilities"].values()) - 1) < 0.01
    assert "CM2" in shap["masked_features"]                      # not entered, so the page leaves it out
    assert inputs["raw_carry_marks"]["CM1"]["mark"] == 8         # the mark used, on the subject's own scale
    boot = lect.get("/lecturer/api/bootstrap").json["offerings"][0]["students"][0]
    assert boot["why"] == row["why"]


def test_explanation_stays_out_of_the_audit_log(app, admin_client):
    # The explanation is not copied into the audit log.
    lect, _, student = _predicted_class(app, admin_client)
    assert lect.patch(student, json={"absences": 5}).status_code == 200
    last = AuditLog.query.filter_by(logAction="EDIT_ENROLLMENT").order_by(AuditLog.logID.desc()).first()
    assert last.logDetail["old"]["absences"] == 6 and "why" not in last.logDetail["old"]


def test_only_the_class_lecturer_sees_it(app, admin_client):
    # Admins and students can't open the class data.
    _, url, _ = _predicted_class(app, admin_client)
    assert admin_client.get(url).status_code == 403
    student = User.query.filter_by(userRole="S").first()
    student.userMustChangePassword = False
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as s:
        s["uid"] = student.userID
    assert client.get(url).status_code == 403
