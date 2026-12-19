"""ONEEAT_DINNER_REVIEWED_MENUS: which menus dinner recommendation may offer (PM, 12/11).

Off (default) keeps the #239 rule: latest ``verified`` menus only. On also offers
main-course menus with a complete team data review. Nothing is marked cooked.
"""

import copy

import pytest
from conftest import base_conditions, make_catalog
from test_menu_list import REVIEW

from app.planning import catalog as catalog_module
from app.planning.catalog import load_catalog, offerable_menus
from app.planning.menu_tools import R3MenuTools


def _menus(seed, *, course="main", review=True):
    combos = []
    for combo in copy.deepcopy(list(seed.combos)):
        combo["menu_class"] = {**(combo.get("menu_class") or {}), "course": course}
        if review:
            combo["data_review"] = copy.deepcopy(REVIEW)
        combos.append(combo)
    return combos


def _ids(result):
    return {item["menu_id"] for item in result["candidates"]}


def test_switch_off_keeps_verified_only(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    result = R3MenuTools(catalog, reviewed_menus=False).rank_menus(base_conditions(challenge=None))

    assert result["candidates"] == []


def test_switch_on_offers_data_reviewed_main_menus(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    result = R3MenuTools(catalog, reviewed_menus=True).rank_menus(base_conditions(challenge=None))

    assert result["candidates"]
    assert _ids(result) <= {c["combo_id"] for c in seed.combos}
    # The pool changes; the one-call ranking and the three-candidate cap do not.
    assert len(result["candidates"]) <= 3


def test_switch_on_still_applies_allergy_filters(tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))
    tools = R3MenuTools(catalog, reviewed_menus=True)

    unknown = tools.rank_menus(base_conditions(challenge=None, allergy_status="unknown"))
    allergic = tools.rank_menus(base_conditions(challenge=None, allergies=["대두", "밀"]))

    # Unknown allergy status never becomes "none"; soy·wheat (soy sauce) stay excluded.
    assert not unknown["candidates"] or all(
        item.get("needs_confirmation") for item in unknown["candidates"]
    )
    for item in allergic["candidates"]:
        combo = catalog.get(item["menu_id"], item["version"])
        assert not {"대두", "밀"} & set(combo["allergens"]["contains"])
    # Seed menus all use soy sauce (대두·밀), so the allergy reaches the rejections.
    assert allergic["rejected"]


def test_side_and_unreviewed_menus_are_never_offered(tmp_path, seed):
    (tmp_path / "s").mkdir()
    (tmp_path / "u").mkdir()
    sides = make_catalog(tmp_path / "s", _menus(seed, course="side"))
    unreviewed = make_catalog(tmp_path / "u", _menus(seed, review=False))

    assert offerable_menus(sides, reviewed=True) == []
    assert offerable_menus(unreviewed, reviewed=True) == []


def test_verified_menus_stay_offered_in_both_modes(verified_catalog):
    for reviewed in (False, True):
        ids = {c["combo_id"] for c in offerable_menus(verified_catalog, reviewed=reviewed)}
        assert "C001" in ids


def test_candidates_say_whether_the_team_cooked_the_menu(tmp_path, seed, verified_catalog):
    # A4·A7 mark data-reviewed menus "조리 확인 전" (R4·R5 #375); verified stay True.
    reviewed = R3MenuTools(make_catalog(tmp_path, _menus(seed)), reviewed_menus=True)
    cooked = R3MenuTools(verified_catalog, reviewed_menus=True)
    conditions = base_conditions(challenge=None)

    new = reviewed.rank_menus(conditions)["candidates"]
    old = cooked.rank_menus(conditions)["candidates"]
    restored = reviewed.recheck_candidates(conditions, new)["candidates"]

    assert new and {c["cooking_confirmed"] for c in new} == {False}
    assert old and {c["cooking_confirmed"] for c in old} == {True}
    assert {c["cooking_confirmed"] for c in restored} == {False}


def test_switch_is_read_from_the_environment(monkeypatch, tmp_path, seed):
    catalog = make_catalog(tmp_path, _menus(seed))

    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS", raising=False)
    assert R3MenuTools(catalog).reviewed_menus is False
    for value in ("on", " ON "):
        monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", value)
        assert R3MenuTools(catalog).reviewed_menus is True
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "true")
    assert catalog_module.dinner_reviewed_menus_enabled() is False


def test_production_catalog_pool(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    wide = catalog_module.load_dinner_catalog()
    offered = offerable_menus(wide, reviewed=True)

    assert offered
    assert all(c["status"] == "verified" or c["menu_class"]["course"] == "main" for c in offered)
    assert any(c["combo_id"].startswith("F") for c in offered)

    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS")
    seed_only = catalog_module.load_dinner_catalog()
    assert not any(c["combo_id"].startswith("F") for c in seed_only.combos)
    assert all(c["status"] == "verified" for c in offerable_menus(seed_only, reviewed=False))
    assert len(load_catalog().combos) == len(seed_only.combos)


# --- #375 review: same eligibility at A7·A8·A9, family exclusions, shared challenge ---


def _real_tools(monkeypatch):
    monkeypatch.setenv("ONEEAT_DINNER_REVIEWED_MENUS", "on")
    catalog = catalog_module.load_dinner_catalog()
    return catalog, R3MenuTools(catalog)


def test_chosen_menu_passes_a7_a8_and_restore_with_the_switch_on(monkeypatch):
    _, tools = _real_tools(monkeypatch)
    conditions = base_conditions(challenge=None)
    chosen = tools.rank_menus(conditions)["candidates"][0]
    presence = [
        {"ingredient_id": i["ingredient_id"], "present": True}
        for i in chosen["photo_targets"] + chosen["manual_ingredients"]
    ]

    plan = tools.recheck_plan(chosen["menu_id"], chosen["version"], conditions, presence)
    restored = tools.recheck_candidates(conditions, [chosen])
    a7 = tools.suggest_alternatives(chosen["menu_id"], chosen["version"], conditions, presence)

    codes = {item["code"] for item in plan["issues"]}
    assert "menu_unavailable" not in codes
    # Converted menus wait only for the parent's label check at A8.
    assert {item["type"] for item in plan["needs_confirmation"]} <= {"label_unchecked"}
    assert [c["menu_id"] for c in restored["candidates"]] == [chosen["menu_id"]]
    assert a7["menu_unavailable"] is False


def test_switch_off_still_refuses_a_data_reviewed_menu_at_recheck(monkeypatch):
    catalog, _ = _real_tools(monkeypatch)
    tools = R3MenuTools(catalog, reviewed_menus=False)

    plan = tools.recheck_plan("F0028", 1, base_conditions(challenge=None), [])

    assert [item["code"] for item in plan["issues"]] == ["menu_unavailable"]


def test_exclusions_filter_individual_recipes_at_ranking_and_recheck(monkeypatch):
    catalog, tools = _real_tools(monkeypatch)
    for value in ("양파", "onion", "사과", "브로콜리", "오이", "파프리카", "표고버섯"):
        cond = base_conditions(
            challenge=None,
            required_exclusions=[value],
        )
        candidates = tools.rank_menus(cond)["candidates"]
        assert len(candidates) == 3, value
        assert all(c["menu_id"].startswith(("F", "M")) for c in candidates)
        assert tools.recheck_candidates(cond, candidates)["candidates"]
        assert any(
            check["code"] == "label_unconfirmed"
            for candidate in candidates
            for check in candidate["needs_confirmation"]
        )
    onion = base_conditions(challenge=None, required_exclusions=["onion"])
    version = catalog.latest_version("F0224")
    ids = {i["ingredient_id"] for i in catalog.get("F0224", version)["ingredients"]}
    presence = [{"ingredient_id": iid, "present": True} for iid in sorted(ids)]
    assert tools.reviewed_menu_detail(onion, "F0224") is None
    assert tools.reviewed_menu_detail(onion, "F0028") is not None
    plan = tools.recheck_plan("F0224", version, onion, presence)
    assert "allergen_hit" in {i["code"] for i in plan["issues"]}
    restored = tools.recheck_candidates(onion, [{"menu_id": "F0224", "version": version}])
    assert not restored["candidates"]
    unknown = base_conditions(challenge=None, required_exclusions=["미등록재료"])
    assert not tools.rank_menus(unknown)["candidates"]


def test_absent_ingredients_do_not_block_converted_alternatives(monkeypatch):
    _, tools = _real_tools(monkeypatch)
    conditions = base_conditions(challenge=None)

    result = tools.rank_menus(conditions, excluded_ingredient_ids=["onion"])

    assert any(item["menu_id"].startswith(("F", "M")) for item in result["candidates"])


# --- #448: an ingredient missing only tonight is not a family exclusion ---


def _a7_inputs(tools, conditions):
    chosen = tools.rank_menus(conditions)["candidates"][0]
    rows = chosen["photo_targets"] + chosen["manual_ingredients"]
    target = rows[0]["ingredient_id"]
    rest = [{"ingredient_id": i["ingredient_id"], "present": True} for i in rows[1:]]
    return chosen, target, rest


def _uses(catalog, candidate, ingredient_id):
    combo = catalog.get(candidate["menu_id"], candidate["version"])
    return any(row["ingredient_id"] == ingredient_id for row in combo["ingredients"])


def test_without_or_absent_ingredient_still_gives_replacements(monkeypatch):
    catalog, tools = _real_tools(monkeypatch)
    conditions = base_conditions(challenge=None)  # allergy "none", no exclusions
    chosen, target, rest = _a7_inputs(tools, conditions)

    without = tools.suggest_alternatives(
        chosen["menu_id"],
        chosen["version"],
        conditions,
        [{"ingredient_id": target, "present": None}, *rest],
        without_ingredient_ids=[target],
    )
    absent = tools.suggest_alternatives(
        chosen["menu_id"],
        chosen["version"],
        conditions,
        [{"ingredient_id": target, "present": False, "presence_reason": "parent_no"}, *rest],
    )

    for result in (without, absent):
        assert len(result["candidates"]) == 3
        assert result["held_reason"] is None
        assert not any(_uses(catalog, c, target) for c in result["candidates"])
    assert without["shopping_ingredients"] == []  # "이 재료 없이" never shops
    assert [row["ingredient_id"] for row in absent["shopping_ingredients"]] == [target]


def test_family_rules_still_require_checked_labels_for_replacements(monkeypatch):
    _, tools = _real_tools(monkeypatch)
    for conditions in (
        base_conditions(challenge=None, allergies=["땅콩"]),
        base_conditions(challenge=None, required_exclusions=["양파"]),
        base_conditions(challenge=None, allergy_status="unknown"),
    ):
        chosen, target, rest = _a7_inputs(tools, conditions)
        result = tools.suggest_alternatives(
            chosen["menu_id"],
            chosen["version"],
            conditions,
            [{"ingredient_id": target, "present": None}, *rest],
            without_ingredient_ids=[target],
        )
        # Unchanged safety rule: A7 offers only menus whose labels are settled.
        assert result["candidates"] == []


def test_rank_menus_rejects_a_menu_using_a_tonight_missing_ingredient(monkeypatch):
    catalog, tools = _real_tools(monkeypatch)
    conditions = base_conditions(challenge=None)
    chosen, target, _ = _a7_inputs(tools, conditions)

    result = tools.rank_menus(conditions, unavailable_ingredient_ids=[target])

    assert result["candidates"]
    assert not any(_uses(catalog, c, target) for c in result["candidates"])
    rejected = next(r for r in result["rejected"] if r["menu_id"] == chosen["menu_id"])
    assert [i["code"] for i in rejected["issues"]] == ["ingredient_unavailable"]
    assert target in rejected["issues"][0]["target"]["ingredient_ids"]
    with pytest.raises(ValueError, match="unknown unavailable"):
        tools.rank_menus(conditions, unavailable_ingredient_ids=["없는재료"])


def test_shared_challenge_options_give_candidates_and_reach_graph_b(monkeypatch):
    catalog, tools = _real_tools(monkeypatch)
    for vegetable in ("브로콜리", "당근", "파프리카", "애호박"):
        conditions = base_conditions(challenge={"vegetable": vegetable})
        candidates = tools.rank_menus(conditions)["candidates"]
        assert candidates, vegetable
        chosen = candidates[0]
        plan = tools.recheck_plan(chosen["menu_id"], chosen["version"], conditions, [])
        # Graph B asks the taste question only when the plan carries the vegetable.
        assert plan["challenge_vegetable"] == vegetable
        combo = catalog.get(chosen["menu_id"], chosen["version"])
        option = next(o for o in combo["challenge_slot"]["options"] if o["vegetable"] == vegetable)
        assert option["placement"] == "separate_on_plate"
        assert option["source"] == catalog_module.SHARED_CHALLENGE_SOURCE
        # The parent sees how to shape, prepare and serve it, not just the name (R3 review).
        assert plan["challenge_guide"] == {
            "form": option["form"],
            "prep": option["prep"],
            "serve": option["serve"],
        }
    # 시금치 is a side dish in the seed, so it is not shared: no candidate, as before.
    assert tools.rank_menus(base_conditions(challenge={"vegetable": "시금치"}))["candidates"] == []


def test_shared_option_skips_a_vegetable_the_menu_already_uses(monkeypatch):
    catalog, _ = _real_tools(monkeypatch)
    menu = max((c for c in catalog.combos if c["combo_id"] == "F0124"), key=lambda c: c["version"])
    used = {r["name"] for r in menu["ingredients"] if r["role"] != "challenge"}
    offered = {o["vegetable"] for o in menu["challenge_slot"]["options"]}

    assert not any(vegetable in name for vegetable in offered for name in used)
    assert "당근" not in offered


def test_broccoli_spelling_variant_counts_as_the_same_vegetable(monkeypatch):
    # R3 review: the source spells it 브로컬리 here; none may get a second 브로콜리 option.
    catalog, _ = _real_tools(monkeypatch)
    for menu_id in (
        "F0458",
        "F0462",
        "F0464",
        "F0475",
        "F0476",
        "F0503",
        "F0506",
        "F0525",
        "F0526",
    ):
        menu = max(
            (c for c in catalog.combos if c["combo_id"] == menu_id), key=lambda c: c["version"]
        )
        assert any("브로콜리" in r["name"] for r in menu["ingredients"]), menu_id
        assert "브로콜리" not in {o["vegetable"] for o in menu["challenge_slot"]["options"]}, (
            menu_id
        )


def test_plan_without_a_challenge_has_no_guide(monkeypatch):
    _, tools = _real_tools(monkeypatch)
    conditions = base_conditions(challenge=None)
    chosen = tools.rank_menus(conditions)["candidates"][0]
    plan = tools.recheck_plan(chosen["menu_id"], chosen["version"], conditions, [])

    assert plan["challenge_vegetable"] is None
    assert plan["challenge_guide"] is None


def test_switch_off_catalog_has_no_shared_options(monkeypatch):
    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS", raising=False)
    catalog = catalog_module.load_dinner_catalog()

    assert not any(
        o.get("source") == catalog_module.SHARED_CHALLENGE_SOURCE
        for c in catalog.combos
        for o in c["challenge_slot"]["options"]
    )
