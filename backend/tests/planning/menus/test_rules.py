"""R3 shared safety rules (``rules.check_combo``) that the menu-first flow relies on.

``R3MenuTools.rank_menus`` (A2~A3), ``suggest_alternatives`` (A7) and ``recheck_plan``
(A8~A9) all call ``check_combo``. These tests used to go through the removed
``R3DinnerTools`` search/validate API; they now check the rules directly so the
coverage does not depend on any graph.
"""

import copy
from datetime import date

import pytest
from conftest import all_labels, base_conditions, make_catalog

from app.planning import rules
from app.planning.catalog import Catalog
from app.planning.conditions import parse
from app.planning.menu_tools import R3MenuTools
from app.planning.school_meal import build_school_meal


def check(catalog, combo_id, version=1, **overrides):
    """(issue codes, confirmation codes) for one combination under base conditions."""
    combo = catalog.get(combo_id, version)
    issues, confirm = rules.check_combo(
        combo, parse(base_conditions(**overrides), catalog), catalog
    )
    return [e["code"] for e in issues], [e["code"] for e in confirm]


def passing(catalog, **overrides):
    """Combination IDs with no rule violation (confirmations may remain)."""
    return {
        c["combo_id"] for c in catalog.combos if not check(catalog, c["combo_id"], **overrides)[0]
    }


# ---- versions -------------------------------------------------------------------


def test_retired_newer_version_hides_verified_older(tmp_path, verified_catalog):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    v2 = copy.deepcopy(combos[0])
    v2["version"], v2["status"] = 2, "retired"
    catalog = make_catalog(tmp_path, combos + [v2])
    assert catalog.published(("verified",)) == []

    tools = R3MenuTools(catalog)
    cond = base_conditions(product_labels=all_labels(catalog))
    assert tools.rank_menus(cond)["candidates"] == []
    result = tools.recheck_plan("C001", 1, cond, [])
    assert [e["code"] for e in result["issues"]] == ["menu_unavailable"]


# ---- allergy and exclusions ------------------------------------------------------


def test_allergy_excludes_every_active_ingredient(seed):
    allowed = passing(seed, allergies=["대두"], challenge=None)
    assert allowed, "salt-seasoned combinations should remain"
    for combo_id in allowed:
        rows = seed.get(combo_id, 1)["ingredients"]
        assert all("대두" not in r["allergens"] for r in rows if r["role"] != "challenge")


def test_unsafe_optional_ingredient_blocks_the_combination(seed):
    """C007 says '김치가 있으면 올린다'; dropping kimchi silently would leave that step."""
    shrimp_kimchi = {"status": "confirmed", "product_id": "k1", "allergens": ["새우"]}
    by_label = {
        "allergies": ["새우"],
        "challenge": None,
        "product_labels": {"kimchi": shrimp_kimchi},
    }
    by_name = {"required_exclusions": ["배추김치"], "challenge": None}
    for cond in (by_label, by_name):
        allowed = passing(seed, **cond)
        assert "C007" not in allowed and allowed


def test_latest_conditions_are_checked_including_the_challenge_vegetable(verified_catalog):
    labels = all_labels(verified_catalog)
    assert check(verified_catalog, "C001", product_labels=labels) == ([], [])
    assert (
        "allergen_hit"
        in check(verified_catalog, "C001", product_labels=labels, allergies=["대두"])[0]
    )
    assert (
        "allergen_hit"
        in check(verified_catalog, "C001", product_labels=labels, required_exclusions=["브로콜리"])[
            0
        ]
    )


def test_unknown_allergy_status_needs_confirmation_without_ingredient_codes(verified_catalog):
    combo = copy.deepcopy(verified_catalog.combos[0])
    for row in combo["ingredients"]:
        row.update(allergens=[], processed=False)
    catalog = Catalog(
        (combo,),
        {
            iid: {**item, "allergens": [], "processed": False}
            for iid, item in verified_catalog.ingredients.items()
        },
    )
    issues, confirm = check(catalog, "C001", allergy_status="unknown")
    assert issues == [] and "allergy_status_unknown" in confirm


def test_unclear_allergy_and_labels_need_confirmation(verified_catalog):
    labels = all_labels(verified_catalog)

    def confirm(**over):
        return check(verified_catalog, "C001", product_labels=labels, **over)[1]

    assert "allergy_unknown" in confirm(allergy_status="unknown")
    cond = parse(
        {k: v for k, v in base_conditions(product_labels=labels).items() if k != "allergy_status"},
        verified_catalog,
    )
    _, missing = rules.check_combo(verified_catalog.get("C001", 1), cond, verified_catalog)
    assert "allergy_status_missing" in [e["code"] for e in missing]
    assert "allergy_unresolved" in confirm(allergies=["모름"])
    assert "exclusion_unresolved" in confirm(required_exclusions=["땅콩버터"])
    partial = {**labels, "soy_sauce": {"status": "confirmed"}}
    assert (
        "label_unconfirmed"
        in check(verified_catalog, "C001", product_labels=partial, allergies=["땅콩"])[1]
    )


@pytest.mark.parametrize(
    "override",
    [
        {"allergies": False},
        {"allergies": [{"code": "egg"}]},
        {"required_exclusions": "peanut"},
        {"servings": {"adults": "2"}},
        {"preferences": {"allow_shopping": "yes"}},
        {"appliances": "stove"},
        {"challenge": "브로콜리"},
        {"product_labels": ["soy_sauce"]},
    ],
)
def test_malformed_conditions_are_held_not_trusted(verified_catalog, override):
    assert "conditions_invalid" in check(verified_catalog, "C001", **override)[1]


def test_old_allergy_flag_does_not_replace_allergy_status(verified_catalog):
    raw = {k: v for k, v in base_conditions().items() if k != "allergy_status"}
    cond = parse({**raw, "allergy_unknown": False}, verified_catalog)
    _, confirm = rules.check_combo(verified_catalog.get("C001", 1), cond, verified_catalog)
    assert "allergy_status_missing" in [e["code"] for e in confirm]


# ---- appliances, school meal, portions -------------------------------------------


def test_appliance_any_of_and_meal_overlap_filter(seed):
    assert passing(seed, appliances=["air_fryer"], challenge=None) == {"C005"}
    lunch = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    allowed = passing(seed, school_meal=lunch, challenge=None)
    assert "C001" not in allowed and allowed


def test_meal_rules(verified_catalog):
    labels = all_labels(verified_catalog)
    overlap = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    assert check(verified_catalog, "C001", product_labels=labels, school_meal=overlap) == (
        ["meal_overlap"],
        [],
    )
    failed = {"status": "mapping_failed", "items": []}
    # None of today's lunch menus is in the overlap dictionary: nothing to compare with,
    # so the menu stays open (#429). The waiting screen says the overlap is unchecked.
    assert check(verified_catalog, "C001", product_labels=labels, school_meal=failed) == ([], [])
    assert check(
        verified_catalog, "C001", product_labels=labels, school_meal={"status": "none"}
    ) == ([], [])


def test_an_unmapped_lunch_neither_empties_the_candidates_nor_blocks_approval(verified_catalog):
    """#429: 12/17 운영에서 급식 7개가 모두 사전에 없어 추천이 0개로 보류됐다."""
    tools = R3MenuTools(verified_catalog)
    lunch = build_school_meal(
        [
            {
                "source_id": "school-1",
                "date": "2026-12-17",
                "meal": "lunch",
                "confirmed": True,
                "items": [{"menu": m, "allergy_numbers": None} for m in ("현미밥", "소고기미역국")],
            }
        ],
        source_id="school-1",
        meal_date=date(2026, 12, 17),
    )
    assert lunch["status"] == "mapping_failed"
    without = base_conditions(product_labels=all_labels(verified_catalog))
    cond = {**without, "school_meal": lunch}

    ranked = tools.rank_menus(cond)["candidates"]
    assert ranked and ranked == tools.rank_menus(without)["candidates"]
    menu = ranked[0]["candidate_id"]
    present = [
        {"ingredient_id": i["ingredient_id"], "present": True, "source": "manual"}
        for i in verified_catalog.get(menu, 1)["ingredients"]
    ]
    result = tools.recheck_plan(menu, 1, cond, present)
    assert "meal_mapping_failed" not in {i["code"] for i in result["issues"]}
    assert result["ok"] is tools.recheck_plan(menu, 1, without, present)["ok"] is True


def test_an_unmapped_lunch_keeps_the_allergy_rules(verified_catalog):
    labels = all_labels(verified_catalog)
    failed = {"status": "mapping_failed", "items": []}
    for allergy in ({"allergies": ["닭고기"]}, {"allergy_status": "unknown"}):
        result = check(
            verified_catalog, "C001", product_labels=labels, school_meal=failed, **allergy
        )
        assert result == check(verified_catalog, "C001", product_labels=labels, **allergy)
        assert result != ([], [])


def test_a_malformed_lunch_is_still_invalid(verified_catalog):
    issues, confirm = check(verified_catalog, "C001", school_meal="bad")
    assert "conditions_invalid" in issues + confirm


def test_appliances_and_portions_use_latest_conditions(verified_catalog):
    labels = all_labels(verified_catalog)
    assert (
        "appliance_unavailable"
        in check(verified_catalog, "C001", product_labels=labels, appliances=[])[0]
    )
    assert (
        "portion_out_of_range"
        in check(
            verified_catalog, "C001", product_labels=labels, servings={"adults": 5, "children": 2}
        )[0]
    )


# ---- challenge vegetable -----------------------------------------------------------


def test_challenge_vegetable_required_unless_skipped(seed):
    spinach = {"vegetable": "시금치"}
    assert passing(seed, challenge=spinach) == {"C003", "C004"}
    skipped = passing(seed, challenge=spinach, preferences={"skip_challenge_today": True})
    assert len(skipped) > 2


@pytest.mark.parametrize(
    "option_fields",
    [
        {"prep": "잘게 다져 볶음에 섞는다", "placement": "mixed_in"},
        {"prep": "퓌레로 준비한다", "placement": "separate_on_plate", "recognizable": False},
        {"prep": "부드럽게 만든다", "placement": "separate_on_plate", "recognizable": False},
    ],
)
def test_hidden_challenge_needs_a_way_to_tell_the_child(tmp_path, verified_catalog, option_fields):
    """Team decision: a bite counts when the child knew it was that vegetable."""
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    combos[0]["challenge_slot"]["options"][0].update(option_fields)
    catalog = make_catalog(tmp_path, combos)
    issues, _ = check(catalog, "C001", product_labels=all_labels(catalog))
    assert "challenge_awareness_missing" in issues
    assert (
        R3MenuTools(catalog).rank_menus(base_conditions(product_labels=all_labels(catalog)))[
            "candidates"
        ]
        == []
    )


def test_mixed_challenge_with_awareness_is_allowed(tmp_path, verified_catalog):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    option = combos[0]["challenge_slot"]["options"][0]
    option.update(
        prep="잘게 다져 볶음에 섞는다",
        placement="mixed_in",
        awareness={
            "method": "show_before_cooking",
            "how": "다지기 전에 브로콜리를 보여 주고 이름을 알려 줘요",
        },
    )
    catalog = make_catalog(tmp_path, combos)
    assert check(catalog, "C001", product_labels=all_labels(catalog)) == ([], [])
    # An empty explanation is not enough.
    option["awareness"]["how"] = " "
    blank = make_catalog(tmp_path, combos)
    assert (
        "challenge_awareness_missing" in check(blank, "C001", product_labels=all_labels(blank))[0]
    )


# ---- product-dependent raw materials ---------------------------------------------


def test_soy_sauce_wheat_follows_whether_it_always_contains_wheat(seed):
    # 진간장 always has wheat; 국간장 depends on the product (전통식은 콩·소금뿐).
    assert {"soybean", "wheat"} <= seed.ingredient_allergens("soy_sauce")
    assert "soybean" in seed.ingredient_allergens("soup_soy_sauce")
    assert "wheat" not in seed.ingredient_allergens("soup_soy_sauce")
    assert seed.is_processed("soup_soy_sauce")


def test_wheat_allergy_leaves_soup_soy_sauce_to_the_parent_label_check(seed):
    # C003 has no other wheat source: the parent's label decides, not a blanket exclusion.
    combo = seed.get("C003", 1)
    issues, confirm = rules.check_combo(combo, parse(base_conditions(allergies=["밀"]), seed), seed)
    assert not any(e["code"] == "allergen_hit" for e in issues)
    assert any(
        e["code"] == "label_unconfirmed" and e["target"]["ingredient_id"] == "soup_soy_sauce"
        for e in confirm
    )

    def hits(label_allergens):
        label = {"status": "confirmed", "product_id": "p-soup", "allergens": label_allergens}
        cond = base_conditions(allergies=["밀"], product_labels={"soup_soy_sauce": label})
        found = rules.check_combo(combo, parse(cond, seed), seed)[0]
        return {e["target"].get("ingredient_id") for e in found if e["code"] == "allergen_hit"}

    assert "soup_soy_sauce" in hits(["대두", "밀"])  # a label with wheat blocks it
    assert "soup_soy_sauce" not in hits(["대두"])  # a wheat-free label lets it through


def test_labels_are_asked_only_when_the_family_avoids_something(verified_catalog):
    # A confirmed "none" family has nothing to read a label for; "unknown" is never "none".
    assert "label_unconfirmed" not in check(verified_catalog, "C001", product_labels={})[1]
    for over in (
        {"allergies": ["땅콩"]},
        {"required_exclusions": ["양파"]},
        {"allergy_status": "unknown"},
        {"allergies": ["모름"]},
    ):
        assert "label_unconfirmed" in check(verified_catalog, "C001", product_labels={}, **over)[1]
