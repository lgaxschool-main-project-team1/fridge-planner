"""Draft food groups for school menus outside the reviewed dictionary (#79 기본 A)."""

from datetime import date

import pytest

from app.r3.meal_records import weekly_balance
from app.r3.school_meal import build_school_meal, food_groups_by_rule

SOURCE = "neis:B10:7010057"


@pytest.mark.parametrize(
    ("name", "groups"),
    [
        ("흰쌀밥", ("곡류",)),
        ("소고기미역국 (5.6.16)", ("단백질", "채소")),
        ("배추김치 (9)", ("채소",)),
        ("마파두부#", ("단백질",)),
        ("닭갈비(국내산)", ("단백질",)),  # text in parentheses is ignored
        ("요구르트(딸기)", ("유제품",)),  # flavour, not a fruit serving
        ("떡갈비", ("단백질",)),  # not rice cake
        ("콩나물국", ("채소",)),  # not soybean protein
        ("감자조림", ("곡류",)),  # Korean food guide: potato is a grain
        ("배", ("과일",)),
        ("배추된장국", ("채소",)),  # "배" inside another word is not a pear
        ("우유", ("유제품",)),
    ],
)
def test_rules_give_a_draft_group(name, groups):
    assert food_groups_by_rule(name) == groups


@pytest.mark.parametrize("name", ["잡채", "미니핫도그", "", None, "★"])
def test_unknown_menus_stay_unclassified(name):
    assert food_groups_by_rule(name) is None


def lunch_row(*menus):
    return {
        "source_id": SOURCE,
        "date": "2026-11-18",
        "meal": "lunch",
        "confirmed": True,
        "items": [{"menu": m, "allergy_numbers": None} for m in menus],
    }


def test_rule_groups_are_marked_and_never_used_for_meal_overlap():
    meal = build_school_meal(
        [lunch_row("흰쌀밥", "소고기미역국", "잡채")],
        source_id=SOURCE,
        meal_date=date(2026, 11, 18),
    )
    rice, soup, japchae = meal["items"]
    assert (rice["food_groups"], rice["food_group_source"]) == (["곡류"], "reviewed")
    assert (soup["food_groups"], soup["food_group_source"]) == (["단백질", "채소"], "rule")
    assert (japchae["food_groups"], japchae["food_group_source"]) == (None, None)
    # Overlap tags come from the reviewed dictionary only: a rule guess must not
    # make a menu look "mapped" for the dinner overlap check.
    assert soup["main_category"] is None and soup["cooking_type"] is None
    assert meal["status"] == "partial"


def test_weekly_lunch_groups_include_rule_drafts_from_confirmed_lunches():
    lunch = build_school_meal(
        [lunch_row("소고기미역국", "배추김치", "우유")],
        source_id=SOURCE,
        meal_date=date(2026, 11, 18),
    )
    week = weekly_balance(
        date(2026, 11, 16),
        [lunch],
        [],
        household_id="h1",
        child_id="c1",
        school_source_id=SOURCE,
    )
    assert week["school_lunch"]["food_groups"] == {"단백질": 1, "유제품": 1, "채소": 1}
