# Tests that the tutorial matches the pages it explains.
import json
import re

import pytest

from tests.conftest import ROOT

STATIC = ROOT / "app" / "static"
PAGES = {"admin": 7, "lecturer": 6, "student": 5}
STEPS = {"admin": 25, "lecturer": 20, "student": 10}


def _html(role):
    # The page of one role.
    return (ROOT / "app" / "templates" / role / "dashboard.html").read_text(encoding="utf-8")


def _tutorial(role):
    # The role's pages as (view, label, step lines).
    text = (STATIC / "js" / "tutorial-steps.js").read_text(encoding="utf-8")
    part = re.search(rf"^  {role}: \[\n(.*?)^  \],", text, re.S | re.M).group(1)
    pages = re.findall(r"\{ view: '(\w+)', label: '([^']+)', steps: \[\n(.*?)^    \] \}", part, re.S | re.M)
    return [(view, label, re.findall(r"^      \{ el: .*$", steps, re.M)) for view, label, steps in pages]


@pytest.mark.parametrize("role", PAGES)
def test_pages_match_the_sidebar(role):
    # The tour follows the sidebar tabs in order and misses none.
    tabs = re.findall(r"""<div class="nav-item[^>]*switchView\('(\w+)', this\)">.*?<span class="nav-label">([^<]+)</span>""",
                      _html(role), re.S)
    assert [(v, label.replace("&", "&amp;")) for v, label, _ in _tutorial(role)] == tabs
    assert len(tabs) == PAGES[role] and sum(len(s) for *_, s in _tutorial(role)) == STEPS[role]


@pytest.mark.parametrize("role", PAGES)
def test_every_element_exists(role):
    # Every #id a step points at is on the page or made by its scripts.
    made = _html(role) + (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    for view, _label, steps in _tutorial(role):
        for line in steps:
            selectors = " ".join(re.findall(r"(?:el|filled): '([^']+)'", line))
            for name in re.findall(r"#([\w-]+)", selectors):
                assert f'id="{name}"' in made, f"{role}/{view}: #{name}"


@pytest.mark.parametrize("role", PAGES)
def test_every_page_has_both_pictures(role):
    # Each page has a light and a dark picture, and a place for every number.
    boxes = json.loads((STATIC / "img" / "tutorial" / "boxes.json").read_text(encoding="utf-8"))[role]
    for view, _label, steps in _tutorial(role):
        assert len(boxes[view]["boxes"]) == len(steps), f"{role}/{view}: run tools/tutorial_shots.py again"
        for theme in ("light", "dark"):
            assert (STATIC / "img" / "tutorial" / role / f"{view}-{theme}.webp").stat().st_size > 1000


@pytest.mark.parametrize("role", PAGES)
def test_button_is_on_the_profile_page(role):
    # Show Tutorial sits in the Profile heading and is switched on.
    html = _html(role)
    assert 'id="showTutorial"' in html.split('id="view-profile"')[1].split('id="profileMount"')[0]
    assert f"initTutorial('{role}')" in html
