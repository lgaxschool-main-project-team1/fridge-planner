"""Kitchen wording for gram amounts (display only, 식품안전나라 1큰술 = 15g 기준)."""

import pytest

from app.planning.measures import household_reading


@pytest.mark.parametrize(
    ("name", "low", "high", "shown"),
    [
        ("포도씨유", 12, 12, "약 2½작은술 (12g)"),
        ("간장", 30, 30, "약 2큰술 (30g)"),
        ("설탕", 7.4, 7.4, "약 1½작은술 (7.4g)"),
        ("후춧가루", 0.27, 0.27, "한 꼬집 (0.27g)"),
        ("소금", 1.24, 1.24, "한 꼬집 (1.24g)"),
        ("소금", 1.25, 1.25, "약 ½작은술 (1.25g)"),  # ¼작은술 boundary rounds up
        ("소금", 0.04, 0.04, "한 꼬집 (0.04g)"),
        ("다진 마늘", 5, 10, "약 1작은술~2작은술 (5g~10g)"),
        ("참기름", 1, 5, "약간~약 1작은술 (1g~5g)"),  # liquid: no pinch
        ("설탕", 1, 5, "한 꼬집~약 1작은술 (1g~5g)"),
        ("물", 300, 300, "300ml"),
        ("멸치육수", 250, 500, "250~500ml"),
        ("우유", 200, 200, "약 200ml"),
        ("우유", 60, 60, "약 4큰술 (60g)"),  # ml only above 4큰술
        ("감자전분", 15, 15, "약 1큰술 (15g)"),
    ],
)
def test_seasonings_read_in_spoons_and_water_in_ml(name, low, high, shown):
    assert household_reading(name, "g", low, high) == shown


@pytest.mark.parametrize(
    ("name", "unit", "low", "high"),
    [
        ("양파", "g", 12, 12),  # count food: no basis per piece
        ("마늘", "g", 10, 10),  # whole cloves, not minced
        ("청경채", "g", 20, 20),  # ends in 채, not 청
        ("당근", "g", 20, 20),
        ("식용유", "g", 90, 90),  # more than 4큰술: grams read better
        ("간장", "큰술", 1, 1),  # already a kitchen unit
        ("소금", "적당량", None, None),
    ],
)
def test_other_amounts_stay_as_they_are(name, unit, low, high):
    assert household_reading(name, unit, low, high) is None


def test_menu_detail_carries_the_reading_next_to_unchanged_amounts(seed, monkeypatch):
    from conftest import base_conditions

    from app.planning import menu_tools
    from app.planning.menu_tools import R3MenuTools

    monkeypatch.setattr(menu_tools, "is_data_reviewed", lambda combo: True)
    detail = R3MenuTools(seed).reviewed_menu_detail(base_conditions(challenge=None), "C001")
    for row in detail["ingredients"]:
        amount = row["amount"] or {}
        expected = household_reading(row["name"], row["unit"], amount.get("min"), amount.get("max"))
        assert row["display_amount"] == expected
