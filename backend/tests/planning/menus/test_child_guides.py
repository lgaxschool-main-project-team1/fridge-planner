"""Child's-portion guide by the youngest child's age (child_guides.json)."""

import pytest
from conftest import base_conditions

from app.api.menus import GuideStep
from app.planning import child_guides
from app.planning.catalog import load_catalog
from app.planning.conditions import parse
from app.planning.menu_tools import R3MenuTools, _child_tip
from app.tools.recipe_tts import recipe_step_sentences


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(include_imported=True)


def latest(catalog, menu_id):
    return max((c for c in catalog.combos if c["combo_id"] == menu_id), key=lambda c: c["version"])


def cond(catalog, **over):
    return parse(base_conditions(**over), catalog)


@pytest.mark.parametrize(
    ("ages", "band"), [((), "4-5"), ((4, 7), "4-5"), ((5,), "4-5"), ((6, 8), "6-8")]
)
def test_the_youngest_child_picks_the_band(ages, band):
    assert child_guides.band_for(ages) == band


def test_every_shipped_guide_is_valid_and_matches_a_served_menu(catalog):
    records = child_guides.load_records()
    assert records
    guided = {(c["combo_id"], c["version"]) for c in catalog.combos if c.get("child_guide")}
    for record in records:
        assert child_guides.record_problems(record) == [], record["combo_id"]
        assert (record["combo_id"], record["version"]) in guided, record["combo_id"]


def test_card_tip_follows_the_age_band(catalog):
    bulgogi = latest(catalog, "M00107")
    bands = bulgogi["child_guide"]
    assert _child_tip(bulgogi, cond(catalog)) == bands["4-5"]["tip"]
    assert _child_tip(bulgogi, cond(catalog, child_ages=[7])) == bands["6-8"]["tip"]
    # A bad age never blocks the plan: strictest band, no invalid field.
    bad = cond(catalog, child_ages="일곱")
    assert bad.invalid_fields == ()
    assert _child_tip(bulgogi, bad) == bands["4-5"]["tip"]


def test_a_split_menu_keeps_its_instruction_first(catalog):
    mackerel = latest(catalog, "M00429")
    tip = _child_tip(mackerel, cond(catalog))
    assert tip == f"{mackerel['split']['instruction']} {mackerel['child_guide']['4-5']['tip']}"


def test_recipe_steps_end_with_the_band_steps(catalog):
    tools = R3MenuTools(catalog, reviewed_menus=True)
    conditions = base_conditions(challenge=None, child_ages=[7])
    steps = tools.reviewed_menu_detail(conditions, "M00107")["steps"]
    child = steps["guide"]["steps"]["child"]
    band = latest(catalog, "M00107")["child_guide"]["6-8"]["steps"]
    assert [s["text"] for s in child] == [s["text"] for s in band]
    assert child[0]["no"] == len(steps["guide"]["steps"]["common"]) + 1
    assert recipe_step_sentences(steps)[-1].endswith(band[-1]["text"])
    # The API serves guide steps through GuideStep; a missing field was a 500 on the detail.
    assert all(GuideStep.model_validate(s) for s in child)

    no_child = tools.reviewed_menu_detail(
        base_conditions(challenge=None, servings={"adults": 2, "children": 0}), "M00107"
    )
    assert no_child["steps"]["guide"]["steps"]["child"] == []
