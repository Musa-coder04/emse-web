# Tests for the search for better settings.
import pandas as pd

from ml.params import DEFAULT_SETTINGS
from ml.tune import candidates, objective, search, tune_allowed
from tests.conftest import make_frame


def test_candidates_start_first_and_distinct():
    # The search starts from the current settings, with no repeats.
    c = candidates("xgb", DEFAULT_SETTINGS["xgb"], 8)
    assert c[0] == DEFAULT_SETTINGS["xgb"] and len(c) == 8
    assert len({repr(sorted(x.items())) for x in c}) == 8


def test_candidates_stop_when_grid_is_exhausted():
    # RF grid: 2 * 4 * 5 = 40 combinations
    assert len(candidates("rf", DEFAULT_SETTINGS["rf"], 48)) == 40


def test_objective_excludes_last_checkpoint_for_coursework():
    # The average leaves out the last checkpoint for coursework-only subjects.
    assert objective({1: 0.6, 2: 0.8, 3: 1.0}, 3, exclude_last=True) == 0.7
    assert objective({1: 0.6, 2: 0.8}, 2, exclude_last=False) == 0.7


def test_search_is_deterministic_and_reports_progress():
    # The same search gives the same result twice.
    calls = []
    a = search(make_frame(), 2, DEFAULT_SETTINGS, 2, False, progress=lambda d, t: calls.append((d, t)))
    b = search(make_frame(), 2, DEFAULT_SETTINGS, 2, False)
    assert a.settings == b.settings and calls == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert set(a.metrics["random_forest"]) == {"1", "2"} and a.seconds_per_candidate > 0
    assert a.meta["search"]["n_per_model"] == 2 and a.meta["settings"] == a.settings


def test_coursework_only_tunes_xgb_only():
    # Coursework-only subjects tune XGBoost only.
    r = search(make_frame(), 2, {"xgb": DEFAULT_SETTINGS["xgb"]}, 2, True)
    assert r.rf is None and "rf" not in r.settings and "2" not in r.metrics["xgboost"]


def test_tune_refused_with_tiny_tier():
    # Auto-tune is refused when a tier has too few students.
    df = make_frame()
    df = pd.concat([df[df.final_mark >= 15].head(5), df[df.final_mark < 15]])  # 5 On Track rows in total
    ok, why = tune_allowed(df, 2, False)
    assert not ok and "On Track" in why


def test_tune_allowed_normal_and_single_coursework_checkpoint():
    # Auto-tune needs at least two carry marks.
    assert tune_allowed(make_frame(), 2, False) == (True, None)
    ok, why = tune_allowed(make_frame(slots=1), 1, True)
    assert not ok and "at least two carry marks" in why
