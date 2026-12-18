"""식품안전나라 레시피 메뉴가 정식 카탈로그에 함께 실리는지와 그 안전장치."""

import json

import pytest
from planning_helpers import confirmed_conditions

from app.planning.catalog import IMPORTED, IMPORTED_HOME, load_catalog
from app.planning.display_fixes import DUPLICATES
from app.planning.importers.foodsafety_catalog import build, stored_inputs
from app.planning.menu_tools import R3MenuTools

MILK_WORDS = ("우유", "치즈", "버터", "생크림", "요거트", "요구르트")
# Named like dairy but not dairy (the per-name allergen table gives 땅콩, 대두 only).
NOT_DAIRY = ("땅콩버터",)


@pytest.fixture(scope="module")
def full():
    return load_catalog(include_imported=True)


def imported(catalog):
    return [c for c in catalog.combos if c["combo_id"].startswith("F")]


def test_default_catalog_is_the_seed_only(seed):
    # Service, worker and the C001 demo mount (combos.json only) must not see them.
    assert not [c for c in seed.combos if c["combo_id"].startswith("F")]
    assert not [i for i in seed.ingredients if i.startswith("fs_")]


def test_opt_in_catalog_loads_seed_and_every_imported_menu(full, seed):
    stored = json.loads(IMPORTED[0].read_text("utf-8"))
    stored += json.loads(IMPORTED_HOME[0].read_text("utf-8"))
    # An agreeing child split review adds one new version of its menu (#309).
    added = sum(c["version"] > 1 and "child_split_review" in c for c in full.combos)
    assert len(full.combos) == len(seed.combos) + len(stored) + added
    assert len(stored) > 900


def test_stored_files_match_the_importer(seed):
    drafts, corrections, review = stored_inputs()
    combos, ingredients, _ = build(drafts, seed, corrections, review)
    assert combos == json.loads(IMPORTED[0].read_text("utf-8"))
    assert ingredients == json.loads(IMPORTED[1].read_text("utf-8"))


def test_imported_menus_invent_nothing_unreviewed(full):
    for combo in imported(full):
        assert combo["challenge_slot"]["options"] == []
        # A split comes only from an agreeing AI child split review (#309).
        assert combo["split"] is None or "child_split_review" in combo
        assert combo["time"]["measured"] is False


def test_unmapped_ingredients_need_a_label_check_and_score_nothing(full):
    generated = [i for i in full.ingredients.values() if i["ingredient_id"].startswith("fs_")]
    assert generated
    for item in generated:
        assert item["processed"] is True and item["food_group"] == "미확인"
    for combo in imported(full):
        for row in combo["ingredients"]:
            if row["ingredient_id"].startswith("fs_"):
                assert row["ingredient_id"] in combo["allergens"]["may_contain_via_processed"]


def test_milk_allergy_removes_every_menu_with_a_dairy_row():
    full = load_catalog(include_imported=True)  # own copy: statuses change below
    for combo in full.combos:
        combo["status"] = "verified"  # in-memory only: rank every menu
    tools = R3MenuTools(full)
    result = tools.rank_menus(confirmed_conditions(full, challenge=None, allergies=["우유"]))
    rejected = {r["menu_id"] for r in result["rejected"]}
    dairy = {
        c["combo_id"]
        for c in imported(full)
        if c["combo_id"] not in DUPLICATES  # hidden copies are never ranked
        and any(
            word in row["name"] and row["name"] not in NOT_DAIRY
            for row in c["ingredients"]
            for word in MILK_WORDS
        )
    }
    assert dairy and dairy <= rejected
    assert not dairy & {c["menu_id"] for c in result["candidates"]}


def test_unreviewed_fermented_seasonings_count_soy_and_wheat(full):
    # CLAUDE.md: 양념 원재료(간장→대두·밀). Reviewed master rows keep the team's codes.
    rows = [
        row
        for combo in imported(full)
        for row in combo["ingredients"]
        if row["ingredient_id"].startswith("fs_")
        and any(word in row["name"] for word in ("간장", "된장", "고추장", "쌈장", "굴소스"))
    ]
    assert rows
    for row in rows:
        assert {"대두", "밀"} <= set(row["allergens"]), row["name"]
