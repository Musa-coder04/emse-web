import pytest

from ml.params import DEFAULT_SETTINGS, build_estimator, sample_weight, validate_settings


def _with(kind, **changes):
    return {**DEFAULT_SETTINGS, kind: {**DEFAULT_SETTINGS[kind], **changes}}


def test_defaults_validate():
    assert validate_settings(DEFAULT_SETTINGS, with_rf=True) == DEFAULT_SETTINGS


@pytest.mark.parametrize("field,value", [("learning_rate", 0.0005), ("learning_rate", 1.5),
    ("learning_rate", "abc"), ("learning_rate", None), ("learning_rate", True), ("max_depth", 3.5),
    ("max_depth", 11), ("min_child_weight", 0)])
def test_validate_rejects_bad_xgb(field, value):
    with pytest.raises(ValueError):
        validate_settings(_with("xgb", **{field: value}), with_rf=True)


@pytest.mark.parametrize("rf", [{"min_samples_leaf": 21}, {"max_depth": 31}, {"balanced": "yes"},
                                {"max_depth": 0}])
def test_validate_rejects_bad_rf_and_bool(rf):
    with pytest.raises(ValueError):
        validate_settings(_with("rf", **rf), with_rf=True)


def test_rejects_unknown_field():
    with pytest.raises(ValueError):
        validate_settings(_with("xgb", n_estimators=50), with_rf=True)


def test_rf_depth_blank_means_no_limit():
    for blank in (None, ""):
        assert validate_settings(_with("rf", max_depth=blank), True)["rf"]["max_depth"] is None


def test_numbers_as_strings_are_parsed():
    s = validate_settings(_with("xgb", learning_rate="0.1", max_depth="4"), True)
    assert s["xgb"]["learning_rate"] == 0.1 and s["xgb"]["max_depth"] == 4


def test_error_names_the_field():
    with pytest.raises(ValueError, match="Learning rate"):
        validate_settings(_with("xgb", learning_rate=9), True)


def test_coursework_only_needs_no_rf():
    assert "rf" not in validate_settings({"xgb": DEFAULT_SETTINGS["xgb"]}, with_rf=False)


def test_build_uses_fixed_values():
    p = build_estimator("xgb", DEFAULT_SETTINGS["xgb"], seed=1).get_params()
    assert p["n_jobs"] == 1 and p["n_estimators"] == 300 and p["max_depth"] == 2
    rp = build_estimator("rf", DEFAULT_SETTINGS["rf"], seed=1).get_params()
    assert rp["max_features"] == 0.5 and rp["max_depth"] == 8 and rp["min_samples_leaf"] == 2


def test_sample_weight_only_when_balanced():
    y = [0, 0, 0, 1]
    assert sample_weight({"balanced": False}, y) is None
    w = sample_weight({"balanced": True}, y)
    assert w[3] > w[0]
