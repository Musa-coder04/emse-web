# Tests for training both models.
from ml.params import DEFAULT_SETTINGS
from ml.train_subject import train
from tests.conftest import make_frame


def test_rf_is_scored_at_every_checkpoint():
    # Both models are scored at every checkpoint.
    _, rf, meta, metrics = train(make_frame(slots=3), 3, DEFAULT_SETTINGS)
    assert set(metrics["random_forest"]) == {"1", "2", "3"} == set(metrics["xgboost"])
    assert meta["rf_training"] == "masked" and rf is not None


def test_settings_are_recorded_and_used():
    # The chosen settings are used and saved.
    s = {**DEFAULT_SETTINGS, "xgb": {**DEFAULT_SETTINGS["xgb"], "max_depth": 5}}
    xgb, _, meta, _ = train(make_frame(), 2, s)
    assert meta["settings"] == s and xgb.get_params()["max_depth"] == 5


def test_no_baseline_returns_no_rf():
    # Random Forest can be left out.
    _, rf, meta, metrics = train(make_frame(), 2, {"xgb": DEFAULT_SETTINGS["xgb"]}, with_baseline=False)
    assert rf is None and metrics["random_forest"] == {} and meta["rf_params"] is None
