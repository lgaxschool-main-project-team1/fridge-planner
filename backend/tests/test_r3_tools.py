"""R3 tools: allergens, amounts/shortage, catalog, search, alternatives, compose, validate."""

import copy
import json

import pytest
from conftest import all_labels, base_conditions, make_catalog, stock_all

from app.r3 import R3DinnerTools, allergens
from app.r3.catalog import DATA_DIR, Catalog, CatalogError, load_catalog
from app.r3.conditions import parse
from app.r3.planner import active_rows
from app.r3.quantities import merge_amounts, shortage


def codes(result, key):
    return [e["code"] for e in result[key]]


# ---- allergens --------------------------------------------------------------


def test_allergen_aliases_normalize_to_codes():
    assert allergens.normalize("난류") == "egg"
    assert allergens.normalize("소고기") == "beef"
    assert allergens.normalize("대두") == "soybean"
    assert len(allergens.ALLERGENS) == 22
    with pytest.raises(allergens.UnknownAllergen):
        allergens.normalize("참깨")


def test_shellfish_parent_and_child_rules():
    assert allergens.hits({"oyster"}, {"shellfish"}) == {"oyster"}
    # Avoiding oyster blocks an ingredient labelled only as generic shellfish.
    assert allergens.hits({"shellfish"}, {"oyster"}) == {"oyster"}
    assert allergens.hits({"abalone"}, {"oyster"}) == frozenset()
    assert allergens.hits({"shellfish"}, iter(["oyster"])) == {"oyster"}


def test_catalog_rejects_duplicate_ingredient_master_id(tmp_path):
    master = json.loads((DATA_DIR / "ingredients.json").read_text("utf-8"))
    path = tmp_path / "ingredients.json"
    path.write_text(json.dumps([*master, {**master[0], "allergens": []}]), "utf-8")
    with pytest.raises(CatalogError, match=master[0]["ingredient_id"]):
        load_catalog(ingredients_path=path)


def test_catalog_checks_ranges_and_checklist_shape(tmp_path, verified_catalog):
    combo = copy.deepcopy(verified_catalog.combos[0])
    combo["ingredients"][0]["amount"]["adult"] = {"min": 20, "max": 10}
    with pytest.raises(CatalogError, match="min.*max"):
        make_catalog(tmp_path, [combo])
    combo = copy.deepcopy(verified_catalog.combos[0])
    combo["verification"]["checklist"] = True
    with pytest.raises(CatalogError, match="checklist"):
        make_catalog(tmp_path, [combo])


@pytest.mark.parametrize("field", ["allergies", "required_exclusions"])
def test_explicit_null_is_not_an_empty_family_list(seed, field):
    assert field in parse(base_conditions(**{field: None}), seed).invalid_fields
    assert field not in parse(base_conditions(**{field: []}), seed).invalid_fields


def test_unknown_allergy_blocks_approval_without_ingredient_codes(verified_catalog):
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
    tools = R3DinnerTools(catalog)
    cond, stock = base_conditions(), stock_all(catalog)
    plan = tools.compose_plan(tools.search_allowed_combinations(cond, stock), cond, stock, None)
    blocked = tools.validate_plan(plan, {**cond, "allergy_status": "unknown"}, stock)
    assert not blocked["ok"]
    assert "allergy_status_unknown" in codes(blocked, "needs_confirmation")


@pytest.mark.parametrize("invalid_value", [True, -1, float("inf"), float("nan")])
def test_bad_stock_values_stay_unconfirmed(seed, invalid_value):
    ingredient = {"ingredient_id": "onion", "name": "양파", "unit": "g", "min": 1, "max": 2}
    stock = [{"ingredient_id": "onion", "unit": "g", "value": invalid_value, "confirmed": True}]
    assert shortage([ingredient], stock, seed)["items"][0]["status"] == "quantity_unknown"


# ---- conditions ----------------------------------------------------------------


def test_conditions_keep_what_cannot_be_interpreted(seed):
    cond = parse(
        {
            "allergies": ["대두", "모름"],
            "required_exclusions": ["배추김치", "땅콩버터", "peanut"],
            "product_labels": {
                "soy_sauce": {"status": "confirmed"},  # no product_id / allergens
                "oil": {"status": "confirmed", "product_id": "p1", "allergens": []},
            },
        },
        seed,
    )
    assert cond.avoid == {"soybean", "peanut"}
    assert cond.excluded_ids == {"kimchi"}  # Korean name resolved to the master id
    assert cond.unresolved_allergies == ("모름",)
    assert cond.unresolved_exclusions == ("땅콩버터",)
    assert cond.allergy_status == "missing"
    assert set(cond.labels) == {"oil"}


# ---- amounts and shortage ------------------------------------------------------


def test_amounts_scale_per_person_and_fixed_per_batch(seed):
    cond = parse(base_conditions(), seed)
    rows = {
        r["ingredient_id"]: r
        for r in merge_amounts(active_rows(seed.get("C001", 1), cond), cond.servings)
    }
    assert (rows["chicken_thigh"]["min"], rows["chicken_thigh"]["max"]) == (290, 370)
    assert (rows["soy_sauce"]["min"], rows["soy_sauce"]["max"]) == (2, 3)  # per batch
    assert "carrot" not in rows and rows["broccoli"]["min"] == 10


def _row(iid, unit, lo, optional=False):
    return {
        "ingredient_id": iid,
        "name": iid,
        "unit": unit,
        "min": lo,
        "max": lo,
        "optional": optional,
    }


def test_shortage_statuses_never_convert_units(seed):
    rows = [
        _row("chicken_thigh", "g", 290),
        _row("onion", "g", 100),
        _row("zucchini", "g", 100),
        _row("carrot", "g", 10),
        _row("broccoli", "g", 10),
        _row("salt", "꼬집", 1),
        _row("kimchi", "g", 30, optional=True),
    ]
    inventory = [
        {"ingredient_id": "chicken_thigh", "value": 300, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 60, "unit": "g", "confirmed": True},
        {"ingredient_id": "onion", "value": 30, "unit": "g", "confirmed": True},
        {"ingredient_id": "zucchini", "value": 1, "unit": "ea", "confirmed": True},
        {"name": "당근", "value": None, "unit": None, "confirmed": False},
    ]
    result = shortage(rows, inventory, seed)
    status = {r["ingredient_id"]: r["status"] for r in result["items"]}
    assert status == {
        "chicken_thigh": "enough",
        "onion": "short",  # 60 + 30 summed per unit
        "zucchini": "quantity_unknown",  # ea vs g: no conversion
        "carrot": "quantity_unknown",  # unknown is not 0
        "broccoli": "missing",
        "salt": "pantry_assumed",
        "kimchi": "optional_missing",  # "있으면" ingredient: not a purchase
    }
    assert result["to_buy"] == ["broccoli", "onion"]
    assert next(r for r in result["items"] if r["ingredient_id"] == "onion")["short_by"] == 10


def test_purchase_count_is_by_ingredient_not_by_unit_row(seed):
    rows = [_row("onion", "g", 100), _row("onion", "ea", 1)]
    assert shortage(rows, [], seed)["to_buy"] == ["onion"]


# ---- catalog ------------------------------------------------------------------------


def test_verified_without_evidence_fails_to_load(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    combos[0]["status"] = "verified"  # no cooking evidence
    with pytest.raises(CatalogError, match="C001"):
        make_catalog(tmp_path, combos)


def test_retired_newer_version_hides_verified_older(tmp_path, verified_catalog):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    v2 = copy.deepcopy(combos[0])
    v2["version"], v2["status"] = 2, "retired"
    catalog = make_catalog(tmp_path, combos + [v2])
    assert catalog.published(("verified",)) == []

    tools = R3DinnerTools(verified_catalog)
    cond = base_conditions(product_labels=all_labels(verified_catalog))
    stock = stock_all(verified_catalog)
    plan = tools.compose_plan(tools.search_allowed_combinations(cond, stock), cond, stock, None)
    result = R3DinnerTools(catalog).validate_plan(plan, cond, stock_all(catalog))
    assert "combination_outdated" in codes(result, "issues")


# ---- search ---------------------------------------------------------------------


def test_production_default_searches_verified_only(seed):
    tools = R3DinnerTools(seed)  # all seed combinations are still candidates
    conditions, stock = base_conditions(), stock_all(seed)
    assert tools.search_allowed_combinations(conditions, stock) == []
    previews = R3DinnerTools(seed, statuses=("candidate",)).search_allowed_combinations(
        conditions, stock
    )
    assert "C001" in {combo["id"] for combo in previews}


def test_allergy_excludes_every_active_ingredient(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    found = tools.search_allowed_combinations(
        base_conditions(allergies=["대두"], challenge=None), stock_all(seed)
    )
    assert found, "salt-seasoned combinations should remain"
    for summary in found:
        rows = seed.get(summary["id"], 1)["ingredients"]
        assert all("대두" not in r["allergens"] for r in rows if r["role"] != "challenge")


def test_unsafe_optional_ingredient_blocks_the_combination(seed):
    """C007 says '김치가 있으면 올린다'; dropping kimchi silently would leave that step."""
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = stock_all(seed)
    shrimp_kimchi = {"status": "confirmed", "product_id": "k1", "allergens": ["새우"]}
    by_label = base_conditions(
        allergies=["새우"], challenge=None, product_labels={"kimchi": shrimp_kimchi}
    )
    by_name = base_conditions(required_exclusions=["배추김치"], challenge=None)
    for cond in (by_label, by_name):
        ids = {c["id"] for c in tools.search_allowed_combinations(cond, stock)}
        assert "C007" not in ids and ids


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
    without = {
        c["id"] for c in tools.search_allowed_combinations(base_conditions(challenge=None), stock)
    }
    shopping = tools.search_allowed_combinations(
        base_conditions(challenge=None, preferences={"allow_shopping": True}), stock
    )
    assert without < {c["id"] for c in shopping}
    assert [len(c["to_buy"]) for c in shopping] == sorted(len(c["to_buy"]) for c in shopping)


def test_ready_combinations_rank_before_ones_needing_confirmation(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    labels = all_labels(seed)
    del labels["curry_roux"]
    found = tools.search_allowed_combinations(
        base_conditions(challenge=None, product_labels=labels), stock_all(seed)
    )
    flags = [bool(c["needs_confirmation"]) for c in found]
    assert flags == sorted(flags) and any(flags) and not all(flags)


# ---- alternatives -----------------------------------------------------------------


def test_suggestions_are_preferences_that_produce_combinations(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    stock = [i for i in stock_all(seed) if i["ingredient_id"] not in ("onion", "broccoli")]
    options = tools.suggest_condition_changes(base_conditions(), stock)
    assert options and all(o["condition_type"] == "preference" for o in options)
    assert {o["id"] for o in options} <= {"allow_shopping", "skip_challenge_today"}

    # Allergy-driven emptiness is never offered as something to change.
    blocked = base_conditions(
        allergies=["대두", "밀", "닭고기", "돼지고기", "쇠고기", "고등어", "오징어"],
        challenge=None,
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
    n = len(combo["common_steps"])
    assert [s["phase"] for s in plan["steps"]][: n + 1] == ["common"] * n + ["split"]
    assert plan["steps"][0]["text"] == combo["common_steps"][0]["text"]
    assert plan["challenge"]["vegetable"] == "브로콜리"


def test_replanning_does_not_loop_between_two_combinations(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond, stock = base_conditions(challenge=None), stock_all(seed)
    combos, first = _plan(tools, cond, stock)
    second = tools.compose_plan(
        combos, cond, stock, tools.validate_plan(first, cond, stock_all(tools.catalog))
    )
    third = tools.compose_plan(
        combos, cond, stock, tools.validate_plan(second, cond, stock_all(tools.catalog))
    )
    picked = [p["combination_id"] for p in (first, second, third)]
    assert len(set(picked)) == 3 and third["tried"] == picked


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
    _, plan = _plan(tools, cond, stock_all(verified_catalog))
    return tools, cond, plan


def test_verified_plan_with_confirmed_labels_passes(ready):
    tools, cond, plan = ready
    assert plan["combination_id"] == "C001"
    result = tools.validate_plan(plan, cond, stock_all(tools.catalog))
    assert result["ok"] and result["issues"] == [] and result["needs_confirmation"] == []


def test_candidate_combination_cannot_be_approved(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond = base_conditions(product_labels=all_labels(seed))
    _, plan = _plan(tools, cond, stock_all(seed))
    assert codes(
        tools.validate_plan(plan, cond, stock_all(tools.catalog)), "needs_confirmation"
    ) == ["combination_not_verified"]


def test_latest_conditions_win_over_the_submitted_plan(ready):
    tools, cond, plan = ready
    soy = tools.validate_plan(plan, {**cond, "allergies": ["대두"]}, stock_all(tools.catalog))
    assert "allergen_hit" in codes(soy, "issues")
    # The challenge vegetable itself is checked against the latest exclusions.
    excluded = tools.validate_plan(
        plan, {**cond, "required_exclusions": ["브로콜리"]}, stock_all(tools.catalog)
    )
    assert "allergen_hit" in codes(excluded, "issues")
    # Appliances are re-checked at approval time.
    no_stove = tools.validate_plan(plan, {**cond, "appliances": []}, stock_all(tools.catalog))
    assert "appliance_unavailable" in codes(no_stove, "issues")


TAMPERS = {
    "no_steps": lambda p: p.update(steps=[]),
    "reversed_steps": lambda p: p.update(steps=list(reversed(p["steps"]))),
    "negative_minutes": lambda p: p["steps"][0].update(minutes=-3),
    "rewritten_text": lambda p: p["steps"][0].update(text="LLM이 바꾼 단계"),
    "unit_changed": lambda p: p["ingredients"][0].update(unit="kg"),
    "amount_zero": lambda p: p["ingredients"][0].update(min=0),
    "challenge_ingredient_dropped": lambda p: p.update(
        ingredients=[i for i in p["ingredients"] if i["ingredient_id"] != "broccoli"]
    ),
    "challenge_removed": lambda p: p.update(challenge=None),
    "challenge_hidden": lambda p: p["challenge"].update(prep="잘게 다져 볶음에 섞는다"),
    "servings_changed": lambda p: p.update(servings={"adults": 5, "children": 2}),
    "steps_none": lambda p: p.update(steps=None),
}


@pytest.mark.parametrize("name", sorted(TAMPERS))
def test_any_change_to_the_composed_plan_is_rejected(ready, name):
    tools, cond, plan = ready
    bad = copy.deepcopy(plan)
    TAMPERS[name](bad)
    result = tools.validate_plan(bad, cond, stock_all(tools.catalog))
    assert "plan_mismatch" in codes(result, "issues") and not result["ok"]


def test_unclear_allergy_and_labels_need_confirmation(ready):
    tools, cond, plan = ready
    unknown = tools.validate_plan(
        plan, {**cond, "allergy_status": "unknown"}, stock_all(tools.catalog)
    )
    assert "allergy_unknown" in codes(unknown, "needs_confirmation")
    missing = {k: v for k, v in cond.items() if k != "allergy_status"}
    assert "allergy_status_missing" in codes(
        tools.validate_plan(plan, missing, stock_all(tools.catalog)), "needs_confirmation"
    )
    vague = tools.validate_plan(plan, {**cond, "allergies": ["모름"]}, stock_all(tools.catalog))
    assert "allergy_unresolved" in codes(vague, "needs_confirmation")
    labels = {**cond["product_labels"], "soy_sauce": {"status": "confirmed"}}
    partial = tools.validate_plan(
        plan, {**cond, "product_labels": labels}, stock_all(tools.catalog)
    )
    assert "label_unconfirmed" in codes(partial, "needs_confirmation")
    odd = tools.validate_plan(
        plan, {**cond, "required_exclusions": ["땅콩버터"]}, stock_all(tools.catalog)
    )
    assert "exclusion_unresolved" in codes(odd, "needs_confirmation")


def test_garbage_plan_is_rejected_not_raised(ready):
    tools, cond, _ = ready
    for plan in (None, [], {"combination_id": ["C001"], "combination_version": {}}):
        assert codes(tools.validate_plan(plan, cond, stock_all(tools.catalog)), "issues") == [
            "unknown_combination"
        ]


def test_portion_rule_uses_latest_servings(ready):
    tools, cond, plan = ready
    big = tools.validate_plan(
        plan, {**cond, "servings": {"adults": 5, "children": 2}}, stock_all(tools.catalog)
    )
    assert "portion_out_of_range" in codes(big, "issues")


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
    option = combos[0]["challenge_slot"]["options"][0]
    option.update(option_fields)
    catalog = make_catalog(tmp_path, combos)
    tools = R3DinnerTools(catalog)
    cond = base_conditions(product_labels=all_labels(catalog))
    # Without awareness: search refuses it, validation rejects a plan built from it.
    assert tools.search_allowed_combinations(cond, stock_all(catalog)) == []
    summary = {"id": "C001", "version": 1, "challenge_vegetable": "브로콜리"}
    plan = tools.compose_plan([summary], cond, stock_all(catalog), None)
    assert "challenge_awareness_missing" in codes(
        tools.validate_plan(plan, cond, stock_all(tools.catalog)), "issues"
    )


def test_mixed_challenge_with_awareness_is_allowed(tmp_path, verified_catalog):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    combos[0]["challenge_slot"]["options"][0].update(
        prep="잘게 다져 볶음에 섞는다",
        placement="mixed_in",
        awareness={
            "method": "show_before_cooking",
            "how": "다지기 전에 브로콜리를 보여 주고 이름을 알려 줘요",
        },
    )
    catalog = make_catalog(tmp_path, combos)
    tools = R3DinnerTools(catalog)
    cond = base_conditions(product_labels=all_labels(catalog))
    combos_found = tools.search_allowed_combinations(cond, stock_all(catalog))
    plan = tools.compose_plan(combos_found, cond, stock_all(catalog), None)
    assert plan["challenge"]["awareness"]["method"] == "show_before_cooking"
    assert tools.validate_plan(plan, cond, stock_all(tools.catalog))["ok"]
    # An empty explanation is not enough.
    plan["challenge"]["awareness"]["how"] = " "
    combos[0]["challenge_slot"]["options"][0]["awareness"]["how"] = " "
    blank = R3DinnerTools(make_catalog(tmp_path, combos))
    assert "challenge_awareness_missing" in codes(
        blank.validate_plan(plan, cond, stock_all(tools.catalog)), "issues"
    )


def test_optional_split_reason_and_challenge_serving(tmp_path, verified_catalog):
    combo = copy.deepcopy(verified_catalog.combos[0])
    del combo["split"]["reason"]
    catalog = make_catalog(tmp_path, [combo])
    tools, stock = R3DinnerTools(catalog), stock_all(catalog)
    for skip in (False, True):
        cond = base_conditions(preferences={"skip_challenge_today": skip})
        choices = tools.search_allowed_combinations(cond, stock)
        plan = tools.compose_plan(choices, cond, stock, None)
        assert plan["split_reason"] is None
        child_steps = [step["text"] for step in plan["steps"] if step["phase"] == "child_finish"]
        assert "덜어 둔 볶음을 아이 접시에 담는다" in child_steps
        assert any("도전 채소" in step for step in child_steps) is not skip


def test_meal_rules(ready):
    tools, cond, plan = ready
    overlap = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    assert codes(
        tools.validate_plan(plan, {**cond, "school_meal": overlap}, stock_all(tools.catalog)),
        "issues",
    ) == ["meal_overlap"]
    failed = {"status": "mapping_failed", "items": []}
    assert codes(
        tools.validate_plan(plan, {**cond, "school_meal": failed}, stock_all(tools.catalog)),
        "needs_confirmation",
    ) == ["meal_mapping_failed"]
    assert tools.validate_plan(
        plan, {**cond, "school_meal": {"status": "none"}}, stock_all(tools.catalog)
    )["ok"]


# ---- round-2 review regressions ---------------------------------------------------


@pytest.mark.parametrize(
    "break_it",
    [
        lambda c: c.update(ingredients=[i for i in c["ingredients"] if i["name"] != "브로콜리"]),
        lambda c: c["verification"].update(cooked_by=True),
        lambda c: c["verification"].update(cooked_by=[]),
        lambda c: c["verification"].update(cooked_by=["R3", "unknown"]),
        lambda c: c["verification"].update(photo_keys=[True]),
        lambda c: c["verification"].update(cooked_on=None),
    ],
)
def test_catalog_rejects_broken_verified_combinations(tmp_path, verified_catalog, break_it):
    combos = [copy.deepcopy(c) for c in verified_catalog.combos]
    break_it(combos[0])
    with pytest.raises(CatalogError):
        make_catalog(tmp_path, combos)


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
def test_malformed_conditions_are_held_not_trusted(ready, override):
    tools, cond, plan = ready
    result = tools.validate_plan(plan, {**cond, **override}, stock_all(tools.catalog))
    assert not result["ok"]
    assert "conditions_invalid" in codes(result, "needs_confirmation")


def test_legacy_allergy_flag_must_be_bool(ready):
    tools, cond, plan = ready
    legacy = {k: v for k, v in cond.items() if k != "allergy_status"} | {"allergy_unknown": None}
    assert "allergy_status_missing" in codes(
        tools.validate_plan(plan, legacy, stock_all(tools.catalog)), "needs_confirmation"
    )


def test_schema_field_is_compared(ready):
    tools, cond, plan = ready
    assert "plan_mismatch" in codes(
        tools.validate_plan({**plan, "schema": "x"}, cond, stock_all(tools.catalog)), "issues"
    )


def test_odd_history_and_exhausted_candidates_do_not_crash(seed):
    tools = R3DinnerTools(seed, statuses=("candidate",))
    cond, stock = base_conditions(challenge=None), stock_all(seed)
    combos = tools.search_allowed_combinations(cond, stock)[:2]
    plan = tools.compose_plan(combos, cond, stock, {"tried": [1, None, combos[0]["id"]]})
    assert plan["combination_id"] == combos[1]["id"]
    every = {"tried": [c["id"] for c in combos]}
    again = tools.compose_plan(combos, cond, stock, every)
    assert again["combination_id"] == combos[-1]["id"] and again["tried"] == every["tried"]


def test_rebuild_plan_returns_the_canonical_plan_for_the_server(ready):
    tools, cond, plan = ready
    tampered = copy.deepcopy(plan)
    tampered["steps"][0]["text"] = "바뀐 문장"
    cond = {**cond, "preferences": {"allow_shopping": True}}
    stock = [i for i in stock_all(tools.catalog) if i["ingredient_id"] != "onion"]
    rebuilt = tools.rebuild_plan(tampered, cond, stock)
    assert rebuilt["steps"] == plan["steps"]
    assert tools.validate_plan(rebuilt, cond, stock)["ok"]
    assert tools.rebuild_plan({"combination_id": "nope"}, cond, []) is None


def test_unknown_required_quantity_blocks_approval(ready):
    tools, cond, plan = ready
    stock = stock_all(tools.catalog)
    for item in stock:
        if item["ingredient_id"] == "chicken_thigh":
            item.update(value=None, confirmed=False)
    combos = tools.search_allowed_combinations(cond, stock)
    assert "inventory_quantity_unknown" in combos[0]["needs_confirmation"]
    rebuilt = tools.rebuild_plan(plan, cond, stock)
    result = tools.validate_plan(rebuilt, cond, stock)
    assert not result["ok"]
    assert "inventory_quantity_unknown" in codes(result, "needs_confirmation")


def test_latest_inventory_enforces_shopping_permission(ready):
    tools, cond, plan = ready
    rebuilt = tools.rebuild_plan(plan, cond, [])
    result = tools.validate_plan(rebuilt, cond, [])
    assert not result["ok"]
    assert "shopping_limit_exceeded" in codes(result, "issues")
    buying = {**cond, "preferences": {"allow_shopping": True}}
    assert "shopping_limit_exceeded" in codes(tools.validate_plan(rebuilt, buying, []), "issues")


def test_latest_inventory_allows_permitted_single_purchase(ready):
    tools, cond, plan = ready
    stock = [i for i in stock_all(tools.catalog) if i["ingredient_id"] != "onion"]
    cond = {**cond, "preferences": {"allow_shopping": True}}
    rebuilt = tools.rebuild_plan(plan, cond, stock)
    assert tools.validate_plan(rebuilt, cond, stock)["ok"]


def test_validation_without_inventory_requires_confirmation(ready):
    tools, cond, plan = ready
    result = tools.validate_plan(plan, cond)
    assert not result["ok"]
    assert "inventory_missing" in codes(result, "needs_confirmation")


def test_submitted_shortage_is_compared_to_latest_inventory(ready):
    tools, cond, plan = ready
    plan["shortage"] = {"items": [], "to_buy": []}
    result = tools.validate_plan(plan, cond, stock_all(tools.catalog))
    assert not result["ok"]
    assert "inventory_changed" in codes(result, "needs_confirmation")
