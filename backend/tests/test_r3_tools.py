"""R3 tools: allergens, amounts/shortage, search, alternatives, compose, validate."""

import copy

import pytest
from conftest import all_labels, base_conditions, make_catalog, stock_all

from app.r3 import R3DinnerTools, allergens
from app.r3.quantities import plan_ingredients, shortage

# ---- allergens --------------------------------------------------------------


def test_allergen_aliases_normalize_to_codes():
    assert allergens.normalize("난류") == "egg"
    assert allergens.normalize("소고기") == "beef"
    assert allergens.normalize("대두") == "soybean"
    assert len(allergens.ALLERGENS) == 22
    with pytest.raises(allergens.UnknownAllergen):
        allergens.normalize("참깨")


def test_shellfish_parent_and_child_rules():
    # Avoiding shellfish (parent) blocks oyster (child).
    assert allergens.hits({"oyster"}, {"shellfish"}) == {"oyster"}
    # Avoiding oyster blocks an ingredient labelled only as generic shellfish.
    assert allergens.hits({"shellfish"}, {"oyster"}) == {"oyster"}
    assert allergens.hits({"abalone"}, {"oyster"}) == frozenset()


# ---- amounts and shortage ------------------------------------------------------


def test_amounts_scale_per_person_and_fixed_per_batch(seed):
    combo = seed.get("C001", 1)
    rows = {
        r["ingredient_id"]: r
        for r in plan_ingredients(combo, {"adults": 2, "children": 1}, "브로콜리", set())
    }
    assert (rows["chicken_thigh"]["min"], rows["chicken_thigh"]["max"]) == (290, 370)
    assert (rows["soy_sauce"]["min"], rows["soy_sauce"]["max"]) == (2, 3)  # per batch
    assert "carrot" not in rows and rows["broccoli"]["min"] == 10


def test_shortage_statuses_never_convert_units(seed):
    rows = [
        {"ingredient_id": "chicken_thigh", "name": "닭", "unit": "g", "min": 290, "max": 370},
        {"ingredient_id": "onion", "name": "양파", "unit": "g", "min": 100, "max": 130},
        {"ingredient_id": "zucchini", "name": "애호박", "unit": "g", "min": 100, "max": 130},
        {"ingredient_id": "carrot", "name": "당근", "unit": "g", "min": 10, "max": 20},
        {"ingredient_id": "broccoli", "name": "브로콜리", "unit": "g", "min": 10, "max": 20},
        {"ingredient_id": "salt", "name": "소금", "unit": "꼬집", "min": 1, "max": 1},
    ]
    inventory = [
        {"ingredient_id": "chicken_thigh", "value": 300, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 50, "unit": "g", "confirmed": True},
        {"ingredient_id": "zucchini", "value": 1, "unit": "ea", "confirmed": True},
        {"name": "당근", "value": None, "unit": None, "confirmed": False},
    ]
    result = shortage(rows, inventory, seed)
    status = {r["ingredient_id"]: r["status"] for r in result["items"]}
    assert status == {
        "chicken_thigh": "enough",
        "onion": "short",
        "zucchini": "quantity_unknown",  # ea vs g: no conversion
        "carrot": "quantity_unknown",  # unknown is not 0
        "broccoli": "missing",
        "salt": "pantry_assumed",
    }
    assert result["to_buy"] == ["onion", "broccoli"]
    assert next(r for r in result["items"] if r["ingredient_id"] == "onion")["short_by"] == 50


# ---- search ---------------------------------------------------------------------


def test_production_default_searches_verified_only(seed):
    tools = R3DinnerTools(seed)  # all seed combinations are still candidates
    assert tools.search_allowed_combinations(base_conditions(), stock_all(seed)) == []


def test_allergy_excludes_required_ingredients(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    ids = {
        c["id"]
        for c in tools.search_allowed_combinations(
            base_conditions(allergies=["대두"], challenge=None), stock_all(seed)
        )
    }
    for combo_id in ids:
        combo = seed.get(combo_id, 1)
        required = [i for i in combo["ingredients"] if not i.get("optional")]
        assert all("대두" not in i["allergens"] for i in required), combo_id


def test_appliance_any_of_and_meal_overlap_filter(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = stock_all(seed)
    no_stove = tools.search_allowed_combinations(
        base_conditions(appliances=["air_fryer"], challenge=None), stock
    )
    assert [c["id"] for c in no_stove] == ["C005"]

    lunch = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    ids = {
        c["id"]
        for c in tools.search_allowed_combinations(
            base_conditions(school_meal=lunch, challenge=None), stock
        )
    }
    assert "C001" not in ids and ids


def test_challenge_vegetable_required_unless_skipped(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = stock_all(seed)
    spinach = {
        c["id"]
        for c in tools.search_allowed_combinations(
            base_conditions(challenge={"vegetable": "시금치"}), stock
        )
    }
    assert spinach == {"C003", "C004"}
    skipped = tools.search_allowed_combinations(
        base_conditions(
            challenge={"vegetable": "시금치"}, preferences={"skip_challenge_today": True}
        ),
        stock,
    )
    assert len(skipped) > 2 and all(c["challenge_vegetable"] is None for c in skipped)


def test_shopping_limit_and_ranking(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = [i for i in stock_all(seed) if i["ingredient_id"] != "onion"]
    cond = base_conditions(challenge=None)
    without = {c["id"] for c in tools.search_allowed_combinations(cond, stock)}
    shopping = tools.search_allowed_combinations(
        base_conditions(challenge=None, preferences={"allow_shopping": True}), stock
    )
    assert without < {c["id"] for c in shopping}
    assert [len(c["to_buy"]) for c in shopping] == sorted(len(c["to_buy"]) for c in shopping)


# ---- alternatives -----------------------------------------------------------------


def test_suggestions_are_preferences_that_produce_combinations(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = [i for i in stock_all(seed) if i["ingredient_id"] not in ("onion", "broccoli")]
    options = tools.suggest_condition_changes(base_conditions(), stock)
    assert options and all(o["condition_type"] == "preference" for o in options)
    assert {o["id"] for o in options} <= {"allow_shopping", "skip_challenge_today"}

    # Allergy-driven emptiness is never offered as something to change.
    blocked = base_conditions(
        allergies=["대두", "밀", "닭고기", "돼지고기", "쇠고기", "고등어", "오징어"], challenge=None
    )
    assert tools.suggest_condition_changes(blocked, stock_all(seed)) == []


def test_apply_change_keeps_protected_conditions(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond = base_conditions(allergies=["egg"], required_exclusions=["peanut"])
    updated = tools.apply_condition_change(
        cond, {"id": "allow_shopping", "condition_type": "preference"}
    )
    assert updated["preferences"]["allow_shopping"] is True
    assert updated["allergies"] == ["egg"] and updated["required_exclusions"] == ["peanut"]
    assert cond["preferences"] == {}  # input not mutated
    with pytest.raises(ValueError):
        tools.apply_condition_change(cond, {"id": "egg", "condition_type": "allergy"})


# ---- compose ------------------------------------------------------------------------


def _plan(tools, cond, stock, feedback=None):
    combos = tools.search_allowed_combinations(cond, stock)
    return combos, tools.compose_plan(combos, cond, stock, feedback)


def test_compose_uses_reviewed_text_and_order(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    _, plan = _plan(tools, base_conditions(), stock_all(seed))
    combo = seed.get(plan["combination_id"], plan["combination_version"])
    assert [s["phase"] for s in plan["steps"]][: len(combo["common_steps"]) + 1] == (
        ["common"] * len(combo["common_steps"]) + ["split"]
    )
    assert plan["steps"][0]["text"] == combo["common_steps"][0]["text"]
    assert plan["challenge"]["vegetable"] == "브로콜리"


def test_compose_skips_combination_rejected_by_feedback(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond, stock = base_conditions(challenge=None), stock_all(seed)
    combos, first = _plan(tools, cond, stock)
    feedback = {
        "ok": False,
        "issues": [{"code": "meal_overlap", "target": {"combination_id": first["combination_id"]}}],
    }
    second = tools.compose_plan(combos, cond, stock, feedback)
    assert second["combination_id"] != first["combination_id"]


def test_compose_without_children_has_no_child_steps_or_challenge(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    _, plan = _plan(tools, base_conditions(servings={"adults": 2, "children": 0}), stock_all(seed))
    assert plan["challenge"] is None
    assert not [s for s in plan["steps"] if s["phase"] == "child_finish"]


# ---- validate -------------------------------------------------------------------------


@pytest.fixture
def ready(verified_catalog):
    tools = R3DinnerTools(verified_catalog)
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    stock = stock_all(verified_catalog)
    _, plan = _plan(tools, cond, stock)
    return tools, cond, plan


def codes(result, key):
    return [e["code"] for e in result[key]]


def test_verified_plan_with_confirmed_labels_passes(ready):
    tools, cond, plan = ready
    assert plan["combination_id"] == "C001"
    assert tools.validate_plan(plan, cond) == {"ok": True, "issues": [], "needs_confirmation": []}


def test_candidate_combination_cannot_be_approved(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond = base_conditions(product_labels=all_labels(seed))
    _, plan = _plan(tools, cond, stock_all(seed))
    result = tools.validate_plan(plan, cond)
    assert codes(result, "needs_confirmation") == ["combination_not_verified"]


def test_allergy_found_at_validation_even_if_search_missed(ready):
    tools, cond, plan = ready
    result = tools.validate_plan(plan, {**cond, "allergies": ["대두"]})
    assert "allergen_hit" in codes(result, "issues") and not result["ok"]


def test_unknown_allergy_and_unconfirmed_label_need_confirmation(ready):
    tools, cond, plan = ready
    result = tools.validate_plan(plan, {**cond, "allergy_unknown": True, "product_labels": {}})
    needs = set(codes(result, "needs_confirmation"))
    assert {"allergy_unknown", "label_unconfirmed"} <= needs


def test_tampered_steps_and_dropped_ingredients_are_rejected(ready):
    tools, cond, plan = ready
    bad = copy.deepcopy(plan)
    bad["steps"][0]["text"] = "LLM이 바꾼 단계"
    bad["ingredients"] = [i for i in bad["ingredients"] if i["ingredient_id"] != "soy_sauce"]
    result = tools.validate_plan(bad, cond)
    assert {"step_not_reviewed", "required_ingredient_omitted"} <= set(codes(result, "issues"))


def test_portion_and_challenge_rules(ready):
    tools, cond, plan = ready
    big = {**plan, "servings": {"adults": 5, "children": 2}}
    assert "portion_out_of_range" in codes(tools.validate_plan(big, cond), "issues")
    changed = copy.deepcopy(plan)
    changed["challenge"]["prep"] = "잘게 다져 볶음에 섞는다"
    assert "challenge_not_reviewed" in codes(tools.validate_plan(changed, cond), "issues")


def test_hidden_form_in_reviewed_option_is_rejected(tmp_path, verified_catalog):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    combos[0]["challenge_slot"]["options"][0]["prep"] = "잘게 다져 둔다"
    catalog = make_catalog(tmp_path, combos)
    tools = R3DinnerTools(catalog)
    cond = base_conditions(product_labels=all_labels(catalog))
    _, plan = _plan(tools, cond, stock_all(catalog))
    assert "form_hidden" in codes(tools.validate_plan(plan, cond), "issues")


def test_meal_rules(ready):
    tools, cond, plan = ready
    overlap = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    assert codes(tools.validate_plan(plan, {**cond, "school_meal": overlap}), "issues") == [
        "meal_overlap"
    ]
    failed = {"status": "mapping_failed", "items": []}
    assert codes(
        tools.validate_plan(plan, {**cond, "school_meal": failed}), "needs_confirmation"
    ) == ["meal_mapping_failed"]
    none = {"status": "none", "items": []}
    assert tools.validate_plan(plan, {**cond, "school_meal": none})["ok"]
