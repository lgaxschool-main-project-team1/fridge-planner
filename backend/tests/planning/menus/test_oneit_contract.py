from copy import deepcopy
from datetime import date, datetime, timedelta

import pytest
from conftest import VERIFIED_EVIDENCE, all_labels, base_conditions, make_catalog
from planning_helpers import confirmations, confirmed_conditions

from app.planning.meal_records import build_meal_record, monthly_report, weekly_balance
from app.planning.menu_tools import R3MenuTools
from app.planning.school_meal import build_school_meal


def test_only_confirmed_lunch_for_the_selected_schedule_enters_dinner_rules():
    source = "songpa-standard-3-5"
    lunch = {
        "source_id": source,
        "date": "2026-11-02",
        "meal": "lunch",
        "confirmed": True,
        "items": [
            {"menu": "쇠고기양팟국(송파) ⑤⑥⑯", "allergy_numbers": [5, 6, 16]},
            {"menu": "미분류 메뉴"},
        ],
    }
    meal = build_school_meal(
        [
            lunch,
            {**lunch, "meal": "dinner", "items": [{"menu": "두부소보로덮밥"}]},
            {**lunch, "source_id": "another-school"},
            {**lunch, "date": "2026-11-03", "confirmed": False},
        ],
        source_id=source,
        meal_date=date(2026, 11, 2),
        allergies=["대두"],
    )
    assert meal["status"] == "partial"
    assert meal["items"][0]["main_category"] == "쇠고기"
    assert meal["items"][0]["cooking_type"] == "국"
    assert meal["items"][0]["allergen_matches"] == ["soybean"]
    assert meal["items"][1]["allergy_numbers"] is None
    assert len(meal["items"]) == 2
    assert (
        build_school_meal([lunch], source_id=source, meal_date=date(2026, 11, 3))["status"]
        == "none"
    )
    assert (
        build_school_meal(
            [{**lunch, "confirmed": False}],
            source_id=source,
            meal_date=date(2026, 11, 2),
        )["status"]
        == "none"
    )
    with pytest.raises(ValueError, match="items list"):
        build_school_meal(
            [{**lunch, "items": {"menu": "돼지두루치기"}}],
            source_id=source,
            meal_date=date(2026, 11, 2),
        )


def test_meal_record_rejects_a_timestamp():
    with pytest.raises(ValueError, match="calendar date"):
        build_meal_record(
            household_id="h1",
            child_id="c1",
            meal_date=datetime(2026, 11, 2, 18),
            plan_id="p1",
            ate=True,
        )


def test_a2_search_does_not_need_refrigerator_inventory(verified_catalog, seed):
    tools = R3MenuTools(verified_catalog)
    conditions = confirmed_conditions(verified_catalog)
    result = tools.rank_menus(conditions, favorite_menu_ids=["C001"])
    assert [c["menu_id"] for c in result["candidates"]] == ["C001"]
    candidate = result["candidates"][0]
    assert candidate["is_new"] is False
    assert candidate["child_tip"]
    assert len(candidate["photo_targets"]) <= 6
    assert R3MenuTools(seed).rank_menus(conditions)["candidates"] == []
    assert tools.rank_menus({**conditions, "allergies": ["닭고기"]})["candidates"] == []
    meal = {"status": "partial", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    assert tools.rank_menus({**conditions, "school_meal": meal})["candidates"] == []


def test_a2_manual_ingredients_mark_pantry_apart_from_photo_overflow(verified_catalog, monkeypatch):
    from app.planning import menu_tools
    from app.planning.catalog import PANTRY

    monkeypatch.setattr(menu_tools, "PHOTO_LIMIT", 1)
    tools = R3MenuTools(verified_catalog)
    candidate = tools.rank_menus(confirmed_conditions(verified_catalog))["candidates"][0]
    manual = candidate["manual_ingredients"]
    assert len(candidate["photo_targets"]) == 1
    assert all(row["pantry"] is False for row in candidate["photo_targets"])
    assert all(row["pantry"] is (row["ingredient_id"] in PANTRY) for row in manual)
    # Both kinds exist here, so a screen must not bundle every manual row.
    assert {row["pantry"] for row in manual} == {True, False}


def test_a8_does_not_turn_existence_into_quantity(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    conditions = confirmed_conditions(verified_catalog)
    checked = confirmations(tools, conditions)
    checked = [
        dict(i, present=False, presence_reason="parent_no")
        if i["ingredient_id"] == "onion"
        else dict(i, presence_reason="appearance_distinct")
        if i["ingredient_id"] == "chicken_thigh"
        else i
        for i in checked
    ]
    result = tools.recheck_plan("C001", 1, conditions, checked)
    items = {i["ingredient_id"]: i for i in result["ingredients"]}
    assert "short_by" not in items["chicken_thigh"]
    assert items["chicken_thigh"]["presence"] is True
    assert items["chicken_thigh"]["presence_reason"] == "appearance_distinct"
    assert items["chicken_thigh"]["to_buy"] is False
    assert items["onion"]["need_max"] >= items["onion"]["need_min"] > 0
    assert items["onion"]["to_buy"] is True
    assert items["onion"]["presence_reason"] == "parent_no"
    assert items["onion"]["unit"] == "g"
    assert result["basis_servings"] == {"adult": 2, "child": 1}
    assert result["ok"] is True
    checked = [
        dict(i, present=None, presence_reason="no_visible_evidence")
        if i["ingredient_id"] == "onion"
        else i
        for i in checked
    ]
    assert (
        tools.pending_presence("C001", 1, conditions, checked)[0]["presence_reason"]
        == "no_visible_evidence"
    )
    unknown = tools.recheck_plan("C001", 1, conditions, checked)
    assert unknown["ingredients"] == []
    assert unknown["ok"] is False
    assert unknown["issues"][0]["code"] == "presence_not_ready"
    checked = [
        dict(i, presence_reason="partially_occluded") if i["ingredient_id"] == "onion" else i
        for i in checked
    ]
    assert (
        tools.pending_presence("C001", 1, conditions, checked)[0]["presence_reason"]
        == "partially_occluded"
    )


def test_a8_label_must_match_current_product_and_cannot_clear_allergy_unknown(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    labels = all_labels(verified_catalog)
    wanted = labels.pop("soy_sauce")
    conditions = confirmed_conditions(verified_catalog, product_labels=labels, allergies=["땅콩"])
    checked = confirmations(tools, conditions)
    result = tools.recheck_plan("C001", 1, conditions, checked)
    choice = {
        "ingredient_id": "soy_sauce",
        "resolution": "label_checked_ok",
        "basis": "product_label",
        "product_id": wanted["product_id"],
        "proof_id": "label-1",
    }
    proofs = {"label-1": {**wanted, "ingredient_id": "soy_sauce"}}
    with pytest.raises(ValueError):
        tools.apply_ingredient_resolutions(
            conditions, result, [choice], current_product_ids={"soy_sauce": "new"}
        )
    for broken in ({"resolution": "exclude"}, {"ingredient_id": "soy_sauce"}):
        with pytest.raises(ValueError):
            tools.apply_ingredient_resolutions(conditions, result, [broken], current_product_ids={})
    applied = tools.apply_ingredient_resolutions(
        conditions,
        result,
        [choice],
        current_product_ids=conditions["current_product_ids"],
        label_proofs=proofs,
    )
    assert (
        tools.recheck_plan(
            "C001", 1, applied["conditions"], checked, recheck_count=applied["recheck_count"]
        )["ok"]
        is True
    )
    changed = {
        **applied["conditions"],
        "allergies": ["대두"],
        "current_product_ids": {"soy_sauce": "replacement"},
    }
    rechecked = tools.recheck_plan(
        "C001", 1, changed, checked, recheck_count=applied["recheck_count"]
    )
    assert rechecked["ok"] is False
    assert any(i["code"] == "allergen_hit" for i in rechecked["issues"])
    assert any(i["type"] == "label_unchecked" for i in rechecked["needs_confirmation"])
    with pytest.raises(ValueError, match="no ingredient confirmation round"):
        tools.apply_ingredient_resolutions(changed, rechecked, [choice], current_product_ids={})
    empty_snapshot = tools.recheck_plan(
        "C001", 1, {**applied["conditions"], "current_product_ids": {}}, checked
    )
    assert empty_snapshot["ok"] is False
    unknown = {
        **conditions,
        "allergy_status": "unknown",
        "unknown_allergy_members": {"soybean": ["아이1"]},
    }
    unknown_check = tools.recheck_plan("C001", 1, unknown, checked)
    assert any(
        item.get("member_alias") == "아이1" and item.get("allergen") == "soybean"
        for item in unknown_check["needs_confirmation"]
    )
    assert all(
        item["allowed"] == ["exclude", "unresolved"] for item in unknown_check["needs_confirmation"]
    )
    with pytest.raises(ValueError):
        tools.apply_ingredient_resolutions(
            unknown,
            unknown_check,
            [choice],
            current_product_ids={"soy_sauce": wanted["product_id"]},
            label_proofs=proofs,
        )


def test_a7_requires_resolved_labels_and_checks_only_new_ingredients(tmp_path, seed):
    combos = [deepcopy(seed.combos[i]) for i in (0, 2)]
    for combo in combos:
        combo.update(status="verified", verification=VERIFIED_EVIDENCE)
        combo["time"]["measured"] = True
    salt = next(row for row in combos[1]["ingredients"] if row["ingredient_id"] == "salt")
    salt["amount"] = {"unit": "약간"}
    tools = R3MenuTools(make_catalog(tmp_path, combos))
    conditions = confirmed_conditions(tools.catalog, challenge=None)
    checked = [
        {"ingredient_id": "garlic", "present": True},
        {"ingredient_id": "chicken_thigh", "present": False, "presence_reason": "parent_no"},
        {"ingredient_id": "radish", "present": None, "presence_reason": "uncertain"},
    ]
    result = tools.suggest_alternatives("C001", 1, conditions, iter(checked))
    candidate = result["candidates"][0]
    assert candidate["menu_id"] == "C003"
    pending = {row["ingredient_id"]: row for row in candidate["pending_presence"]}
    assert "garlic" not in pending
    assert "chicken_thigh" not in pending
    assert pending["radish"]["presence_reason"] == "uncertain"
    replacement_presence = [{"ingredient_id": iid, "present": True} for iid in {*pending, "garlic"}]
    replacement = tools.recheck_plan("C003", 1, conditions, replacement_presence)
    assert replacement["ok"] is True
    salt_result = next(row for row in replacement["ingredients"] if row["ingredient_id"] == "salt")
    assert (salt_result["unit"], salt_result["need_min"], salt_result["need_max"]) == (
        "약간",
        None,
        None,
    )
    without_soup_label = {
        **conditions,
        "current_product_ids": {
            iid: product
            for iid, product in conditions["current_product_ids"].items()
            if iid != "soup_soy_sauce"
        },
    }
    held = tools.suggest_alternatives(
        "C001", 1, without_soup_label, checked, excluded_ingredient_ids=["chicken_thigh"]
    )
    assert held["candidates"] == []
    assert held["held_reason"] == "no_safe_menu"

    # A parent's request to skip an ingredient leaves its observed presence intact.
    unresolved = [
        *checked,
        {"ingredient_id": "soy_sauce", "present": None, "presence_reason": "no_visible_evidence"},
    ]
    substitute = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        unresolved,
        without_ingredient_ids=["soy_sauce"],
    )
    assert [row["menu_id"] for row in substitute["candidates"]] == ["C003"]
    assert substitute["shopping_ingredients"] == []
    recheck = tools.recheck_plan("C001", 1, conditions, unresolved)
    assert recheck["ok"] is False
    assert recheck["issues"][0]["code"] == "presence_not_ready"
    assert all(
        row["ingredient_id"] != "soy_sauce"
        for row in substitute["candidates"][0]["pending_presence"]
    )
    exhausted = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        unresolved,
        without_ingredient_ids=["soy_sauce"],
        confirmation_budget_exhausted=True,
    )
    assert exhausted["candidates"] == []
    assert exhausted["held_reason"] == "no_safe_menu"

    available = {row["ingredient_id"]: row for row in unresolved + replacement_presence}
    already_confirmed = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        available.values(),
        without_ingredient_ids=["soy_sauce"],
        confirmation_budget_exhausted=True,
    )
    assert already_confirmed["candidates"][0]["pending_presence"] == []
    tried = tools.suggest_alternatives(
        "C001", 1, conditions, available.values(), tried_menu_ids=["C003"]
    )
    assert tried["held_reason"] == "no_safe_menu"

    # Keep exclusions picked earlier in the job when searching another menu.
    blocked = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        unresolved,
        without_ingredient_ids=["soy_sauce", "radish"],
    )
    assert blocked["candidates"] == []
    assert blocked["held_reason"] == "no_safe_menu"

    missing_confirmed = [
        dict(row, present=False, presence_reason="parent_no")
        if row["ingredient_id"] == "chicken_thigh"
        else row
        for row in confirmations(tools, conditions)
    ]
    shopping = tools.suggest_alternatives("C001", 1, conditions, missing_confirmed)
    assert [row["ingredient_id"] for row in shopping["shopping_ingredients"]] == ["chicken_thigh"]
    unrelated = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        missing_confirmed,
        excluded_ingredient_ids=["radish"],
    )
    assert unrelated["shopping_ingredients"] == shopping["shopping_ingredients"]
    excluded = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        missing_confirmed,
        excluded_ingredient_ids=["chicken_thigh"],
    )
    assert excluded["shopping_ingredients"] == []
    skip_instead = tools.suggest_alternatives(
        "C001",
        1,
        conditions,
        missing_confirmed,
        without_ingredient_ids=["chicken_thigh"],
    )
    assert skip_instead["shopping_ingredients"] == []


def test_a7_keeps_offering_replacements_when_the_selected_menu_changed(tmp_path, seed):
    combos = [deepcopy(seed.combos[i]) for i in (0, 2)]
    for combo in combos:
        combo.update(status="verified", verification=VERIFIED_EVIDENCE)
        combo["time"]["measured"] = True
    tools = R3MenuTools(make_catalog(tmp_path, combos))
    conditions = confirmed_conditions(tools.catalog, challenge=None)
    checked = [{"ingredient_id": "chicken_thigh", "present": False, "presence_reason": "parent_no"}]
    current = tools.suggest_alternatives("C001", 1, conditions, checked)
    assert current["menu_unavailable"] is False

    # The job still holds C001 v1, but the catalog no longer has that version.
    stale = tools.suggest_alternatives("C001", 2, conditions, checked)
    assert stale["menu_unavailable"] is True
    assert stale["shopping_ingredients"] == []
    assert [c["menu_id"] for c in stale["candidates"]] == ["C003"]
    assert stale["held_reason"] is None
    assert tools.pending_presence("C001", 2, conditions, checked) is None


def test_b_d_only_use_confirmed_records_and_deduplicate_replays():
    common = {"household_id": "h1", "child_id": "c1", "meal_date": date(2026, 11, 2)}
    pending = build_meal_record(**common, plan_id="p1", ate=None, food_groups=["곡류"])
    dinner = build_meal_record(
        **{**common, "meal_date": date(2026, 11, 3)},
        plan_id="p2",
        ate=True,
        vegetable="브로콜리",
        tasted_knowingly=True,
        food_groups=["채소", "곡류", "채소"],
    )
    assert pending["status"] == "unconfirmed"
    assert dinner["tasted_knowingly"] is True
    records = [pending, dinner, dinner, {**dinner, "household_id": "another"}]
    lunch = build_school_meal(
        [
            {
                "source_id": "s",
                "date": "2026-11-02",
                "meal": "lunch",
                "confirmed": True,
                "items": [{"menu": "쇠고기양팟국5.6.16."}],
            }
        ],
        source_id="s",
        meal_date=date(2026, 11, 2),
    )
    args = {"household_id": "h1", "child_id": "c1", "school_source_id": "s"}
    assert lunch["status"] == "ok"
    week = weekly_balance(
        date(2026, 11, 2), [lunch, {**lunch, "status": "cached"}], records, **args
    )
    assert week["school_lunch"]["confirmed_meals"] == 1
    assert week["dinner"]["confirmed_meals"] == 1
    assert week["dinner"]["unconfirmed_meals"] == 1
    assert week["dinner"]["food_groups"] == {"곡류": 1, "채소": 1}
    assert week["tastes"] == {"브로콜리": 1}
    assert week["calendar"][0]["meal_status"] == "unconfirmed"
    assert week["calendar"][1]["tasted_knowingly"] is True
    report = monthly_report(date(2026, 11, 1), [lunch], records, **args)
    assert report["summary"]["dinner"]["confirmed_meals"] == 1
    assert sum(week["taste_total"] for week in report["weeks"]) == 1
    clash = weekly_balance(
        date(2026, 11, 2), [], [dinner, {**dinner, "status": "not_eaten"}], **args
    )
    assert clash["conflicts"]["dinner"] == ["2026-11-03"]
    assert clash["dinner"]["confirmed_meals"] == 0


def test_d_report_uses_calendar_month_and_revalidates_suggestions(verified_catalog):
    start = date(2026, 11, 1)
    records = [
        build_meal_record(
            household_id="h1",
            child_id="c1",
            meal_date=start + timedelta(days=offset),
            plan_id=f"plan-{offset}",
            ate=True,
            food_groups=["채소"],
        )
        for offset in range(-1, 31)
    ]
    report = monthly_report(
        start, [], records, household_id="h1", child_id="c1", school_source_id=None
    )
    assert report["summary"]["dinner"]["confirmed_meals"] == 30
    assert sum(week["dinner"]["confirmed_meals"] for week in report["weeks"]) == 30
    tools = R3MenuTools(verified_catalog)
    conditions = confirmed_conditions(verified_catalog)
    assert [
        row["menu_id"] for row in tools.next_month_menu_plan(conditions, report["summary"])["menus"]
    ] == ["C001"]
    assert (
        tools.next_month_menu_plan({**conditions, "allergies": ["닭고기"]}, report["summary"])[
            "menus"
        ]
        == []
    )


def test_challenge_keeps_for_14_days_then_suggests_one_for_the_parent(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    conditions = confirmed_conditions(verified_catalog)  # current: 브로콜리
    start = date(2026, 11, 1)

    kept = tools.suggest_next_challenge(conditions, start_date=start, as_of=date(2026, 11, 14))
    assert kept == {"status": "keep", "vegetable": "브로콜리", "menu_id": "C001"}

    nxt = tools.suggest_next_challenge(conditions, start_date=start, as_of=date(2026, 11, 15))
    assert nxt == {"status": "suggest", "vegetable": "당근", "menu_id": "C001"}
    done = tools.suggest_next_challenge(
        conditions, start_date=start, as_of=date(2026, 11, 15), previous_vegetables=["당근"]
    )
    assert done["status"] == "no_option"

    unknown = {**conditions, "allergy_status": "unknown"}
    held = tools.suggest_next_challenge(unknown, start_date=start, as_of=date(2026, 11, 15))
    assert held["status"] == "allergy_unconfirmed" and held["vegetable"] is None


def test_current_challenge_is_rechecked_against_new_conditions(verified_catalog):
    # #125: conditions changed within the 14 days -> do not reuse, ask the parent.
    tools = R3MenuTools(verified_catalog)
    changed = confirmed_conditions(verified_catalog, required_exclusions=["브로콜리"])
    result = tools.suggest_next_challenge(
        changed, start_date=date(2026, 11, 1), as_of=date(2026, 11, 5)
    )
    assert result == {"status": "current_invalid", "vegetable": "브로콜리", "menu_id": None}


def test_first_use_lists_options_for_the_parent_without_label_checks(verified_catalog):
    # #125 PM decision: list, parent picks. The real Worker has no labels before A8.
    tools = R3MenuTools(verified_catalog)
    listed = tools.challenge_options(base_conditions(challenge=None))
    assert listed == {
        "status": "ok",
        "options": [
            {"vegetable": "브로콜리", "menu_ids": ["C001"]},
            {"vegetable": "당근", "menu_ids": ["C001"]},
        ],
    }
    excluded = base_conditions(challenge=None, required_exclusions=["브로콜리", "당근"])
    assert tools.challenge_options(excluded) == {"status": "no_option", "options": []}
    no_child = base_conditions(challenge=None, servings={"adults": 2, "children": 0})
    assert tools.challenge_options(no_child)["status"] == "no_child"


def test_a8_label_item_names_the_current_product(verified_catalog):
    # #186: the parent must see which product's label to check.
    tools = R3MenuTools(verified_catalog)
    labels = all_labels(verified_catalog)
    labels.pop("soy_sauce")
    conditions = confirmed_conditions(verified_catalog, product_labels=labels, allergies=["땅콩"])
    checked = confirmations(tools, conditions)

    item = tools.recheck_plan("C001", 1, conditions, checked)["needs_confirmation"][0]
    assert item["type"] == "label_unchecked"
    assert item["product_id"] == conditions["current_product_ids"]["soy_sauce"]
    assert "label_checked_ok" in item["allowed"]

    unknown_product = {**conditions, "current_product_ids": {}}
    items = tools.recheck_plan("C001", 1, unknown_product, checked)["needs_confirmation"]
    assert items and all(i["product_id"] is None for i in items)
    assert all(i["allowed"] == ["exclude", "unresolved"] for i in items)


@pytest.mark.parametrize("allergy", ["대두", "밀"])  # 간장 원재료 (C001 양념)
def test_challenge_options_never_offer_a_menu_with_a_registered_allergen(verified_catalog, allergy):
    # PR #194 review: label-pending menus are allowed, allergens never are.
    tools = R3MenuTools(verified_catalog)
    result = tools.challenge_options(base_conditions(challenge=None, allergies=[allergy]))
    assert result == {"status": "no_option", "options": []}


def test_challenge_options_hold_when_allergy_status_is_not_known(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    for status in ("unknown", None):
        cond = base_conditions(challenge=None, allergy_status=status)
        assert tools.challenge_options(cond) == {"status": "allergy_unconfirmed", "options": []}


def test_challenge_without_a_saved_vegetable_or_with_a_future_start(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    none_saved = confirmed_conditions(verified_catalog, challenge=None)
    result = tools.suggest_next_challenge(
        none_saved, start_date=date(2026, 11, 1), as_of=date(2026, 11, 5)
    )
    assert result["status"] == "no_current"
    future = tools.suggest_next_challenge(
        confirmed_conditions(verified_catalog),
        start_date=date(2026, 11, 10),
        as_of=date(2026, 11, 5),
    )
    assert future["status"] == "invalid_start"
