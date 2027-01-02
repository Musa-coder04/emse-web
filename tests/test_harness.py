# Checks that the test data and setup are valid.
from app.ml_models.features import mark_to_tier
from tests.conftest import make_frame, make_subject


def test_make_frame_has_every_tier():
    # The made-up data has enough students in every tier.
    df = make_frame()
    counts = df["final_mark"].map(mark_to_tier).value_counts()
    assert set(counts.index) == {0, 1, 2} and counts.min() >= 20


def test_admin_can_create_subject_with_dataset(admin_client):
    # The helper really creates a subject with a dataset.
    sub_id = make_subject(admin_client)
    r = admin_client.get(f"/admin/api/subjects/{sub_id}/models")
    assert r.status_code == 200 and r.json["hasDatasets"] is True
