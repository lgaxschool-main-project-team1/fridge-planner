"""R3 #86/#87 follow-up: food-group tie-break and what an approved menu serves."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmations, confirmed_conditions

from app.planning.meal_records import build_meal_record
from app.planning.menu_tools import R3MenuTools


@pytest.fixture
def two_groups(tmp_path, seed):
    """C001 (닭고기 → 단백질) and C007 (면 → 곡류) verified; both offer 당근."""
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        if combo["combo_id"] in ("C001", "C007"):
            combo["status"] = "verified"
            combo["verification"] = dict(VERIFIED_EVIDENCE)
            combo["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def ranked(catalog, counts):
    conditions = confirmed_conditions(catalog, challenge={"vegetable": "당근"})
    result = R3MenuTools(catalog).rank_menus(conditions, food_group_counts=counts)
    return [c["menu_id"] for c in result["candidates"]]


def test_group_missing_from_recorded_meals_counts_as_zero(two_groups):
    # Before: 곡류 (missing) was treated as the most observed, so it tied with 단백질.
    assert ranked(two_groups, {"단백질": 3}) == ["C007", "C001"]
    assert ranked(two_groups, {"곡류": 3}) == ["C001", "C007"]
    assert ranked(two_groups, {"곡류": 1, "단백질": 3}) == ["C007", "C001"]


def test_no_records_keep_the_order_neutral(two_groups):
    assert ranked(two_groups, {}) == ranked(two_groups, None) == ["C001", "C007"]


def approved(catalog, vegetable):
    tools = R3MenuTools(catalog)
    conditions = confirmed_conditions(catalog, challenge={"vegetable": vegetable})
    return tools.recheck_plan("C001", 1, conditions, confirmations(tools, conditions))


def test_approved_plan_names_the_served_challenge_vegetable_and_groups(verified_catalog):
    result = approved(verified_catalog, "브로콜리")
    assert result["ok"] is True
    assert result["name"] == verified_catalog.get("C001", 1)["name"]
    assert result["challenge_vegetable"] == "브로콜리"
    assert result["food_groups"] == ["단백질", "채소"]


@pytest.mark.parametrize("child_count", [0, 1])
def test_recheck_returns_tip_only_with_a_child_serving(verified_catalog, child_count):
    tools = R3MenuTools(verified_catalog)
    conditions = confirmed_conditions(
        verified_catalog, servings={"adults": 2, "children": child_count}
    )
    result = tools.recheck_plan("C001", 1, conditions, confirmations(tools, conditions))

    assert result["ok"] is True
    expected = verified_catalog.get("C001", 1)["split"]["instruction"] if child_count else None
    assert result["child_tip"] == expected


def test_vegetable_not_in_this_menu_is_not_served(verified_catalog):
    # A9 reloads the latest conditions: the week's goal changed to 시금치 while
    # waiting, but C001 offers 브로콜리·당근 only, so 시금치 is not on this plate.
    tools = R3MenuTools(verified_catalog)
    checked = confirmations(tools, confirmed_conditions(verified_catalog))
    latest = confirmed_conditions(verified_catalog, challenge={"vegetable": "시금치"})
    result = tools.recheck_plan("C001", 1, latest, checked)
    assert result["challenge_vegetable"] is None
    assert result["food_groups"] == ["단백질"]


def test_unavailable_menu_serves_nothing(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    result = tools.recheck_plan("C999", 1, confirmed_conditions(verified_catalog), [])
    assert (result["name"], result["challenge_vegetable"], result["food_groups"]) == (
        None,
        None,
        [],
    )


def test_served_fields_feed_the_meal_record(verified_catalog):
    from datetime import date

    plan = approved(verified_catalog, "브로콜리")
    record = build_meal_record(
        household_id="h1",
        child_id="c1",
        meal_date=date(2026, 12, 1),
        plan_id="p1",
        ate=True,
        vegetable=plan["challenge_vegetable"],
        tasted_knowingly=True,
        food_groups=plan["food_groups"],
    )
    assert record["vegetable"] == "브로콜리"
    assert record["food_groups"] == ["단백질", "채소"]
