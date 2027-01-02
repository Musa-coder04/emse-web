# Tests for the At Risk recall warning shown before Apply Model.
import numpy as np
import pandas as pd
import pytest

from app import tuning
from app.db_models import MlModel, ModelEvaluation, db
from ml.params import DEFAULT_SETTINGS
from ml.train_subject import _metrics
from tests.conftest import make_subject


def _s(*recalls):
    # Make scores with these At Risk recalls.
    return {f"CM{k}": {"at_risk_recall": r} for k, r in enumerate(recalls, start=1)}


def test_recall_is_the_share_of_at_risk_students_found():
    # Finding 3 of 4 at-risk students gives 0.75.
    got = _metrics(pd.Series([0, 0, 0, 0, 1, 2]), np.array([0, 0, 0, 1, 0, 2]))
    assert got["at_risk_recall"] == 0.75
    assert _metrics(pd.Series([1, 2]), np.array([1, 2]))["at_risk_recall"] is None   # nobody to find


@pytest.mark.parametrize("new,current,why", [
    (_s(.80, .90), _s(.80, .90), None),
    (_s(.78, .88), _s(.80, .90), None),              # a small change is not worth a warning
    (_s(.60, .70), _s(.80, .90), "drop"),
    (_s(.36, .40), _s(.60, .66), "drop"),            # both apply: the drop says more
    (_s(.36, .40), _s(.36, .40), "low"),
    (_s(.36, .40), {}, "low"),                       # first model of a subject
    (_s(.36, .40), {"CM1": {"macro_f1": .5}}, "low"),  # current model is from before this was saved
    (_s(.80, .90), {}, None),
    ({"CM1": {"macro_f1": .5}}, _s(.80), None),      # result from before this was saved
    (_s(.80), _s(.80, 1.0), None),                   # only compare checkpoints both models have
])
def test_when_it_warns(new, current, why):
    # Warns on a clear drop or a low recall, not on small changes.
    w = tuning.risk_warning(new, current, balanced=False)
    assert (w and w["why"]) == why


def test_warning_values():
    # The warning carries the right averages.
    w = tuning.risk_warning(_s(.30, .40), _s(.60, .70), balanced=False)
    assert w["new"] == pytest.approx(.35) and w["current"] == pytest.approx(.65) and w["balanced"] is False
    assert tuning.risk_warning(_s(.30), {}, balanced=True)["current"] is None


def _manual(client, sub_id):
    # Train once with the default settings.
    r = client.post(f"/admin/api/subjects/{sub_id}/train-manual", json={"settings": DEFAULT_SETTINGS})
    assert r.status_code == 200, r.json
    return r.json["pending"]


def test_pending_result_carries_the_warning(admin_client):
    # The warning reaches the page before Apply Model.
    sub_id = make_subject(admin_client)
    p = _manual(admin_client, sub_id)
    assert all(0 <= p["new"][k][cp]["at_risk_recall"] <= 1 for k in ("xgb", "rf") for cp in ("CM1", "CM2"))
    assert admin_client.post(f"/admin/api/subjects/{sub_id}/apply", json={"jobID": p["jobID"]}).status_code == 200
    p = _manual(admin_client, sub_id)
    assert p["riskWarning"] is None                 # same settings and data as the current model
    new = MlModel.query.filter_by(subID=sub_id, modelAlgorithm="X", modelIsActive=False).one()
    ModelEvaluation.query.filter_by(modelID=new.modelID, evalMetric="at_risk_recall").update({"evalValue": .2})
    db.session.commit()
    w = admin_client.get(f"/admin/api/subjects/{sub_id}/tuning").json["pending"]["riskWarning"]
    assert w["why"] == "drop" and w["new"] == pytest.approx(.2) and w["balanced"] is True
