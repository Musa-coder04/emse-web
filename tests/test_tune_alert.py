# Tests for the alert shown before Auto-tune starts.
from app import tuning
from app.db_models import TuningJob, db
from tests.conftest import make_frame, make_subject


def _preview(client, sub_id, query=""):
    # Open the preview of a subject.
    return client.get(f"/admin/api/subjects/{sub_id}/auto-tune-preview{query}")


def test_preview_shows_records_search_and_time(admin_client):
    # The alert shows the records, search size and time.
    p = _preview(admin_client, make_subject(admin_client)).json
    assert p["records"] == {"total": 200, "tuning": 160, "test": 40, "skipped": 0}
    assert p["level"] == "standard" and p["testSize"] == 0.2
    assert p["combinations"] == {"xgb": 24, "rf": 24} and p["total"] == 48
    assert p["estimateSec"] == 48 * tuning.DEFAULT_SEC_PER_CANDIDATE
    assert TuningJob.query.count() == 0   # looking does not start a run


def test_preview_follows_split_and_level(admin_client):
    # The alert follows the chosen split and level.
    sub_id = make_subject(admin_client)
    admin_client.put("/admin/api/settings/auto-tune-level", json={"level": "quick"})
    p = _preview(admin_client, sub_id, "?testSize=0.3").json
    assert p["records"]["tuning"] == 140 and p["records"]["test"] == 60
    assert p["level"] == "quick" and p["total"] == 16


def test_preview_total_matches_the_run(admin_client):
    # Random Forest has only 40 combinations, so Thorough is not 48 + 48.
    sub_id = make_subject(admin_client)
    admin_client.put("/admin/api/settings/auto-tune-level", json={"level": "thorough"})
    p = _preview(admin_client, sub_id).json
    assert p["combinations"] == {"xgb": 48, "rf": 40}
    job_id = admin_client.post(f"/admin/api/subjects/{sub_id}/auto-tune").json["jobID"]
    assert db.session.get(TuningJob, job_id).jobProgressTotal == p["total"] == 88


def test_preview_coursework_only_has_no_rf(admin_client):
    # Coursework-only subjects show XGBoost only.
    p = _preview(admin_client, make_subject(admin_client, assess="C")).json
    assert p["combinations"] == {"xgb": 24} and p["total"] == 24


def test_preview_leaves_out_records_without_two_marks(admin_client):
    # Records without CM2 are not counted.
    df = make_frame(200)
    df.loc[:9, "CM2"] = None
    r = _preview(admin_client, make_subject(admin_client, frame=df)).json["records"]
    assert r["tuning"] + r["test"] == r["total"] == 190 and r["skipped"] in (0, 10)   # upload may drop them first


def test_preview_refusals(admin_client):
    # A bad split, unknown subject or missing dataset is refused.
    sub_id = make_subject(admin_client)
    assert _preview(admin_client, sub_id, "?testSize=0.5").status_code == 422
    assert _preview(admin_client, sub_id, "?testSize=abc").status_code == 422
    assert _preview(admin_client, 9999).status_code == 404
    r = admin_client.post("/admin/api/subjects", json={"code": "NEW101", "name": "New", "numSlots": 2,
                                                       "assessType": "E", "finalMax": 20})
    r = _preview(admin_client, r.json["subID"])
    assert r.status_code == 422 and "dataset" in r.json["error"]


def test_preview_when_another_run_is_going(admin_client):
    # The alert is refused while another run is going.
    a, b = make_subject(admin_client), make_subject(admin_client, code="MAT101")
    admin_client.post(f"/admin/api/subjects/{a}/auto-tune")
    assert _preview(admin_client, b).status_code == 409


def test_preview_is_admin_only(app):
    # Visitors can't open the alert.
    assert _preview(app.test_client(), 1).status_code in (302, 401, 403)


def test_level_setting_counts_combinations(admin_client):
    # Each level shows its combinations and time.
    d = admin_client.get("/admin/api/settings/auto-tune-level").json
    assert d["combinations"]["thorough"] == {"xgb": 48, "rf": 40}
    assert d["estimateSec"]["thorough"] == 88 * tuning.DEFAULT_SEC_PER_CANDIDATE


def test_settings_that_did_nothing_are_gone(admin_client):
    # Removed settings no longer appear on the page.
    page = admin_client.get("/admin/dashboard").get_data(as_text=True)
    assert "Auto-tune search" in page
    for gone in ("Email notifications", "Auto-retrain on new dataset", "Session timeout",
                 "At Risk alert threshold", "Save settings", "Advanced Options"):
        assert gone not in page
