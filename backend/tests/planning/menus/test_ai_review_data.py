"""AI-reviewed recipe menus (#254 option 1): records, recipe servings, invariants."""

import copy
import json
import re

import pytest
from conftest import base_conditions

from app.planning import allergens
from app.planning.catalog import (
    AI_REVIEWS,
    DATA_DIR,
    attach_reviews,
    content_hash,
    is_data_reviewed,
    load_catalog,
)
from app.planning.menu_tools import R3MenuTools
from app.planning.quantities import amount_range, merge_amounts

RECORDS = json.loads(AI_REVIEWS.read_text("utf-8"))
# Allergy-relevant words in the steps and the allergen an ingredient row must then carry
# (batch-01 rule `unlisted_in_steps`). Matched by code, not by name, so 쇠고기/계란/대하
# rows satisfy 소고기/달걀/새우 in the steps; the AI passes still read the steps.
STEP_KEYWORDS = {
    "간장": "대두",
    "된장": "대두",
    "고추장": "대두",
    "달걀": "알류",
    "우유": "우유",
    "버터": "우유",
    "밀가루": "밀",
    "새우": "새우",
    "땅콩": "땅콩",
    "돼지": "돼지고기",
    "소고기": "쇠고기",
    "닭": "닭고기",
}
# Words that contain a keyword but are not that food (zucchini, peanut butter).
NOT_KEYWORD = ("돼지호박", "땅콩버터")
# Servings the source states ("[ 2인분 ]", "1인분 기준"). F0805's 5인분 is its sauce only.
STATED = {
    f"F{int(d['source']['rcp_seq']):04d}": d["servings_in_source"]
    for d in json.loads((DATA_DIR / "imports" / "foodsafety_drafts.json").read_text("utf-8"))
    if d["servings_in_source"]
}
PARTIAL_SERVINGS = {"F0805"}
SOURCE_REFERENCES = json.loads(
    (DATA_DIR / "reviews" / "foodsafety_servings_sources.json").read_text("utf-8")
)


@pytest.fixture(scope="module")
def full():
    return load_catalog(include_imported=True)


def reviewed_menus(catalog):
    return [c for c in catalog.combos if is_data_reviewed(c)]


def test_every_record_attaches_to_its_menu(full):
    assert {c["combo_id"] for c in reviewed_menus(full)} == {r["combo_id"] for r in RECORDS}


def test_book_and_publication_references_have_versioned_review_records():
    by_id = {record["combo_id"]: record for record in RECORDS}
    assert SOURCE_REFERENCES
    for menu_id, evidence in SOURCE_REFERENCES.items():
        assert evidence["url"].startswith(
            ("https://www.foodsafetykorea.go.kr/", "https://www.10000recipe.com/recipe/")
        )
        assert evidence["basis"].strip()
        assert by_id[menu_id]["recipe_servings"] == evidence["servings"]
        assert by_id[menu_id]["servings_source"] == "source"


# The book page says 1인분, but its own 1인분 kcal is far below the listed amounts (꼬막
# 1,000g at 70kcal), so the label is not taken as evidence (#276: 지훈 결정, hold).
# F0125·F0181·F0298·F0644·F3244: same check against the draft's nutrition (#278 review);
# F0242·F3276 from the same check over every source-stated record (F3276: recipe line);
# F3297 when the check was redone with K-FIND (식약처 영양성분 DB) values: its source 2인분
# also differs from both passes (3). API kcal alone does not hold a menu (F3572·F3574 kept).
SOURCE_LABEL_CONFLICTS = (
    *("F0125", "F0137", "F0162", "F0163", "F0181", "F0242"),
    *("F0298", "F0644", "F3244", "F3276", "F3297"),
)


@pytest.mark.parametrize("menu_id", SOURCE_LABEL_CONFLICTS)
def test_book_label_that_contradicts_its_page_stays_held(full, menu_id):
    assert menu_id not in SOURCE_REFERENCES
    assert not is_data_reviewed(full.get(menu_id, 1))


# AI-estimated servings recheck (#278 review, 서현님 R2): 빵가루·튀김가루·절임 설탕 counted
# at 0 stay under 1.5x, counted in full go over. The steps show what stays in the food:
# F2955 mixes 빵가루 into the patty (and splits it 70g each); F1077 puts 500g into both the
# dough and the coat. Coat-only (F1075) or brine-only (F0824·F2956) sugar is kept.
COATING_RECHECK_HOLDS = ("F1077", "F2955")


@pytest.mark.parametrize("menu_id", COATING_RECHECK_HOLDS)
def test_menu_whose_kept_coating_or_filler_breaks_the_servings_stays_held(full, menu_id):
    assert menu_id not in {record["combo_id"] for record in RECORDS}
    assert not is_data_reviewed(full.get(menu_id, 1))


def test_changed_content_drops_the_review(full):
    record = RECORDS[0]
    combo = copy.deepcopy(full.get(record["combo_id"], record["version"]))
    del combo["data_review"], combo["recipe_servings"], combo["recipe_servings_source"]
    combo.pop("menu_class", None)  # #316 facts are attached after hashing
    combo.pop("guide", None)  # beginner guide is attached after hashing too
    for row in combo["ingredients"]:  # public-recipe amounts replace 적당량 after hashing
        if row.pop("amount_basis", None):
            row["amount"] = {"unit": "적당량"}
    combo["servings_basis"] = {"adults": 2, "children": 1}  # as the importer wrote it
    for step in [*combo["common_steps"], *(s for v in combo["finishes"].values() for s in v)]:
        if "source_text" in step:  # #517 step notes and the adult-only pepper come after hashing
            step["text"] = step.pop("source_text")
    assert content_hash(combo) == record["content_sha256"]
    changed = copy.deepcopy(combo)
    changed["common_steps"][0]["text"] += " "
    attach_reviews([changed], RECORDS)
    assert "data_review" not in changed and "recipe_servings" not in changed


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["combo_id"])
def test_reviewed_menu_invariants(full, record):
    combo = full.get(record["combo_id"], record["version"])
    passes = record["data_review"]["passes"]
    assert combo["recipe_servings"] == record["recipe_servings"] >= 1
    # PM (#261): stated and estimated servings are told apart, and an estimate needs a basis.
    # Servings the source states for the whole recipe win (#276: 지훈 결정, no picking an
    # estimate); the passes stay as the models judged them.
    stated = STATED.get(record["combo_id"])
    if record["combo_id"].startswith("M"):  # the 농정원 recipe states its servings (QNT)
        stated = record["recipe_servings"]
    if evidence := SOURCE_REFERENCES.get(record["combo_id"]):
        assert stated is None or stated == evidence["servings"]
        stated = evidence["servings"]
    if stated and record["combo_id"] not in PARTIAL_SERVINGS:
        assert record["servings_source"] == "source"
        assert record["recipe_servings"] == stated
    else:
        # Both passes estimated the same recipe servings, and that is what the menu uses.
        assert record["servings_source"] == "ai_estimate"
        assert {p["recipe_servings"] for p in passes} == {record["recipe_servings"]}
    assert combo["recipe_servings_source"] == record["servings_source"]
    assert all(isinstance(p["servings_basis"], str) and p["servings_basis"].strip() for p in passes)
    codes = set()
    for ing in combo["ingredients"]:
        codes |= set(full.ingredient_allergens(ing["ingredient_id"]))
        codes |= allergens.normalize_all(ing["allergens"])
    for step in combo["common_steps"]:
        text = step["text"]
        assert "?" not in text, text  # garbled source step
        plain = text
        for compound in NOT_KEYWORD:
            plain = plain.replace(compound, "")
        for word, allergen in STEP_KEYWORDS.items():
            if word in plain:
                assert allergens.normalize_all([allergen]) <= codes, f"{word} in steps, no row"
    assert re.search(r"[.다]\s*$", combo["common_steps"][-1]["text"]), "last step cut off"
    for ing in combo["ingredients"]:
        assert ing["ingredient_id"] in full.ingredients


def test_household_scales_a_recipe(full):
    batch = {"unit": "g", "fixed": {"min": 100.0, "max": 100.0}}
    assert amount_range(batch, {"adults": 2, "children": 1}, 2) == (125.0, 125.0)
    assert amount_range(batch, {"adults": 1, "children": 0}, 1) == (100.0, 100.0)
    assert amount_range(batch, {"adults": 2, "children": 1}) == (100.0, 100.0)  # seed: per batch
    rows = [
        {"ingredient_id": "salt", "name": "소금", "role": "common", "amount": {"unit": "적당량"}}
    ]
    assert merge_amounts(rows, {"adults": 4, "children": 2}, 1)[0]["min"] is None
    rice = [{"ingredient_id": "rice", "name": "쌀", "role": "common", "amount": batch}]
    assert merge_amounts(rice, {"adults": 1, "children": 0}, 1)[0]["amount_basis"] == (
        "household_estimate"
    )
    assert "amount_basis" not in merge_amounts(rice, {"adults": 1, "children": 0})[0]


def test_reviewed_menus_are_listed_for_any_household(full):
    tools = R3MenuTools(full)
    big = base_conditions(challenge=None, servings={"adults": 4, "children": 2})
    listed = {i["menu_id"] for i in tools.menu_list(big, limit=50)["items"]}
    reviewed = {c["combo_id"] for c in reviewed_menus(full)}
    assert listed  # scaled menus are not dropped as portion_out_of_range
    assert listed <= reviewed


def test_review_does_not_change_recommendations(seed, full):
    # Recommendations still use cooked (verified) menus only.
    # #517: imported menus held for missing amounts may be looked at and turned down on the
    # way, so only what reaches the parent is compared.
    full_rank = R3MenuTools(full).rank_menus(base_conditions())
    seed_rank = R3MenuTools(seed).rank_menus(base_conditions())
    assert {k: v for k, v in full_rank.items() if k != "rejected"} == {
        k: v for k, v in seed_rank.items() if k != "rejected"
    }


def test_ai_records_are_not_human_reviews():
    for record in RECORDS:
        review = record["data_review"]
        assert review["method"] == "ai_dual_review"
        assert "reviewed_by" not in review and "cross_checked_by" not in review
        assert {p["direction"] for p in review["passes"]} == {
            "source_to_converted",
            "converted_to_source",
        }
        assert record["content_sha256"].startswith("sha256:")


# ---- family pre-check list (#261 PM: reviewed menus join the list, not recommendations) --
def test_pre_check_list_shows_reviewed_recipe_menus(seed, full):
    tools = R3MenuTools(seed, list_catalog=full)
    listed = {
        i["menu_id"] for i in tools.menu_list(base_conditions(challenge=None), limit=50)["items"]
    }
    reviewed = {c["combo_id"] for c in reviewed_menus(full)}
    assert listed and listed <= reviewed  # no unreviewed recipe menu, no seed menu yet
    # Recommendations keep the seed catalog and its cooked (verified) filter.
    assert tools.rank_menus(base_conditions()) == R3MenuTools(seed).rank_menus(base_conditions())


def test_pre_check_list_applies_family_allergies(seed, full):
    tools = R3MenuTools(seed, list_catalog=full)
    wheat = base_conditions(challenge=None, allergies=["밀"])
    listed = {i["menu_id"] for i in tools.menu_list(wheat, limit=50)["items"]}
    assert "F2977" not in listed  # 수제비: 밀가루
    assert "F3065" in listed  # 국간장: the parent checks the label (#257)
    item = next(i for i in tools.menu_list(wheat, limit=50)["items"] if i["menu_id"] == "F3065")
    assert "label_unconfirmed" in item["needs_confirmation"]


def test_list_without_a_wider_catalog_is_unchanged(seed):
    assert R3MenuTools(seed).menu_list(base_conditions(challenge=None))["status"] == "no_menu"
