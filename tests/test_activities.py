# The old engagement column name still works.
from app.db_models import DatasetRecord, Enrollment, db
from app.ml_models.features import BEHAVIOURAL_COLS
from tests.conftest import make_frame
from tests.test_final_max import _class_with_lecturer, _new_subject, _upload


def test_feature_is_called_activities():
    # The model input is named activities.
    assert "activities" in BEHAVIOURAL_COLS and "engagement" not in BEHAVIOURAL_COLS


def test_dataset_upload_stores_activities(app, admin_client):
    # An uploaded dataset keeps the activities value.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    df = make_frame(n=40)
    df.loc[0, "activities"] = 1
    r = _upload(admin_client, sub_id, df)
    assert r.status_code == 200 and r.json["bad"] == 0, r.json
    rec = DatasetRecord.query.filter_by(dsID=r.json["dsID"]).order_by(DatasetRecord.recNo).first()
    assert rec.recActivities == 1


def test_dataset_upload_accepts_old_engagement_header(app, admin_client):
    # A dataset with the old column name still works.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    df = make_frame(n=40).rename(columns={"activities": "engagement"})
    df.loc[0, "engagement"] = 1
    r = _upload(admin_client, sub_id, df)
    assert r.status_code == 200 and r.json["bad"] == 0, r.json
    assert "engagement" not in str(r.json.get("ignored") or "")
    rec = DatasetRecord.query.filter_by(dsID=r.json["dsID"]).order_by(DatasetRecord.recNo).first()
    assert rec.recActivities == 1


def test_lecturer_sets_activities(app, admin_client):
    # A lecturer can set 1, but 2 is refused.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    lect, off, e = _class_with_lecturer(app, sub_id)
    url = f"/lecturer/api/offerings/{off.offerID}/students/{e.userID}"
    assert lect.patch(url, json={"activities": 2}).status_code == 400
    assert lect.patch(url, json={"activities": 1}).status_code == 200
    db.session.expire_all()
    assert db.session.get(Enrollment, (e.userID, e.offerID)).enrActivities == 1


def test_lecturer_csv_accepts_old_engagement_header(app, admin_client):
    # A lecturer's CSV with the old column name still works.
    sub_id = _new_subject(admin_client, finalMax=20)["subID"]
    lect, off, e = _class_with_lecturer(app, sub_id)
    r = lect.post(f"/lecturer/api/offerings/{off.offerID}/upload",
                  json={"fileName": "m.csv", "text": "studNo;engagement\nS1;1\n", "commit": True})
    assert r.status_code == 200 and not r.json["error"], r.json
    db.session.expire_all()
    assert db.session.get(Enrollment, (e.userID, e.offerID)).enrActivities == 1
