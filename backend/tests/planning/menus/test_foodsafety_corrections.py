"""AI follow-ups to the recipe review (#254, #262): source-quoted ingredient lists and the
per-name allergen table the importer reads. Neither is a person's review."""

import json
import re
from pathlib import Path

import pytest
from conftest import base_conditions

from app.planning import allergens, display_fixes
from app.planning.catalog import is_data_reviewed, load_catalog
from app.planning.importers.foodsafety_catalog import (
    CORRECTIONS,
    DRAFTS,
    INGREDIENT_REVIEW,
    UNITS,
)
from app.planning.menu_tools import R3MenuTools

FIXES = json.loads(CORRECTIONS.read_text("utf-8"))["menus"]
TABLE = json.loads(INGREDIENT_REVIEW.read_text("utf-8"))
DRAFT_BY_ID = {
    f"F{int(d['source']['rcp_seq']):04d}": d for d in json.loads(DRAFTS.read_text("utf-8"))
}
# How a unit may be written in the source line it was copied from.
UNIT_SPELLINGS = {
    "큰술": ("큰술", "Ts", "T", "스푼"),
    "작은술": ("작은술", "ts", "t"),
    "ml": ("ml", "㎖", "mL", "ML", "cc"),
    "g": ("g", "G"),
    "컵": ("컵", "C"),
}


@pytest.fixture(scope="module")
def full():
    return load_catalog(include_imported=True)


DROPS = json.loads(
    (Path(__file__).parents[3] / "app/planning/data/recipe_amounts.json").read_text("utf-8")
)["drops"]


def test_every_corrected_row_quotes_its_source():
    for menu_id, fix in FIXES.items():
        source = DRAFT_BY_ID[menu_id]
        texts = [source.get("source_ingredient_text", "")]
        texts += [i["raw"] for i in source["ingredients"]]
        texts += [s["text"] for s in source["steps"]]
        for row in fix["ingredients"]:
            quote = row["source_quote"]
            assert quote.strip() and any(quote in t for t in texts), (menu_id, row)


def test_corrected_amounts_come_from_the_quote():
    for menu_id, fix in FIXES.items():
        for row in fix["ingredients"]:
            amount, quote = row["amount"], row["source_quote"]
            if amount is None:
                continue  # Catalog-only estimates leave the original correction intact.
            assert amount["unit"] in set(UNITS.values()) and amount["value"] > 0, (menu_id, row)
            spellings = UNIT_SPELLINGS.get(amount["unit"], (amount["unit"],))
            assert any(s in quote for s in spellings), (menu_id, row)
            spelled = re.search(r"[½⅓¼¾⅔/~]|한 ", quote)  # 물 한 컵 = 1컵
            assert spelled or f"{amount['value']:g}" in quote, (menu_id, row)


def test_fixable_corrections_are_what_the_catalog_serves(full):
    repairs = {r["combo_id"]: r for r in json.loads(display_fixes.REPAIRS.read_text("utf-8"))}
    for menu_id, fix in FIXES.items():
        if not fix["fixable"]:
            continue
        combo = full.get(menu_id, 1)
        expected = [display_fixes._fix_typos(r["name"]) for r in fix["ingredients"]]
        expected = [name for name in expected if name != combo["name"]]
        repair = repairs.get(menu_id, {})  # later, sourced changes on top
        expected = [name for name in expected if name not in repair.get("drop", [])]
        expected += [new["name"] for new in repair.get("add", [])]
        # #517: blanching water rows the steps size themselves are dropped.
        drops = set(DROPS.get(menu_id, ()))
        expected = [name for index, name in enumerate(expected) if index not in drops]
        assert [r["name"] for r in combo["ingredients"]] == expected, menu_id


@pytest.mark.parametrize(
    ("menu_id", "name", "grams"),
    [
        ("F0336", "도토리묵", 25),
        ("F0336", "올방개묵", 25),
        ("F0701", "포도씨유", 12),
        ("F0706", "표고버섯", 8),
    ],
)
def test_source_amount_split_across_ingredient_lines(full, menu_id, name, grams):
    combo = full.get(menu_id, 1)
    # F0701·F0706 passed the #406 re-review with these amounts; F0336 stays held.
    assert is_data_reviewed(combo) == (menu_id != "F0336")
    (row,) = (row for row in combo["ingredients"] if row["name"] == name)
    assert row["amount"] == {"unit": "g", "fixed": {"min": grams, "max": grams}}


def test_allergen_table_uses_labeled_codes_and_stays_unreviewed(full):
    valid = set(allergens.ALLERGENS.values())
    for name, entry in TABLE.items():
        assert set(entry["allergens"]) <= valid, name
        assert len(entry["models"]) == 2, name  # Claude ∪ Codex, never one model
    by_food = {}  # one food spelled with and without a space shares its codes (#386)
    for name, entry in TABLE.items():
        by_food.setdefault("".join(name.split()), set()).update(entry["allergens"])
    for item in full.ingredients.values():
        if item.get("allergens_source") == "ai_dual_review":
            food = "".join(item["name"].split())
            if item["ingredient_id"].startswith("hr_"):  # 농정원 home dishes (#417): own review
                assert set(item["allergens"]) >= by_food.get(food, set()), food
            else:
                assert set(item["allergens"]) == by_food[food]
            # An AI judgement keeps the label check and is not a person's review.
            assert item["processed"] is True and item["allergens_reviewed"] is False


def test_known_name_guess_errors_are_fixed(full):
    by_name = {i["name"]: i for i in full.ingredients.values() if i["ingredient_id"][:3] == "fs_"}
    # Substring guesses the two models corrected (#262 batch-01 findings).
    assert "새우" in by_name["대하"]["allergens"]
    assert by_name["돼지등심"]["allergens"] == ["돼지고기"]  # not 쇠고기 via 등심
    assert "돼지고기" not in by_name["돼지호박"]["allergens"]
    assert by_name["스파게티"]["allergens"] == ["밀"]  # not 게 via 스파게티
    assert "조개류" in by_name["관자"]["allergens"]


def test_wheat_family_list_shows_no_menu_with_wheat(seed, full):
    # #262 review: a wheat-allergic family never sees a listed menu with a wheat row.
    tools = R3MenuTools(seed, list_catalog=full)
    cond = base_conditions(challenge=None, allergies=["밀"])
    listed, offset = [], 0
    while page := tools.menu_list(cond, offset=offset, limit=50)["items"]:
        listed += page
        offset += 50
    assert listed
    for item in listed:
        combo = full.get(item["menu_id"], 1)
        assert is_data_reviewed(combo)
        for row in combo["ingredients"]:
            # Same union the filter uses (rules.row_codes), before any label is confirmed.
            codes = set(full.ingredient_allergens(row["ingredient_id"]))
            codes |= allergens.normalize_all(row["allergens"])
            assert "밀" not in codes, (item["menu_id"], row["name"])


def test_wheat_family_detail_matches_the_list(seed, full):
    # #262 review, detail path (#272): a menu with a wheat row never opens, and a menu
    # the list shows opens without wheat; label-check rows show no codes as settled.
    tools = R3MenuTools(seed, list_catalog=full)
    cond = base_conditions(challenge=None, allergies=["밀"])
    wheat = allergens.normalize_all(["밀"])
    opened = blocked = 0
    for combo in full.combos:
        if not (combo["combo_id"].startswith("F") and is_data_reviewed(combo)):
            continue
        has_wheat = any(
            wheat & (set(full.ingredient_allergens(r["ingredient_id"])) | set(r["allergens"]))
            or "밀" in r["allergens"]
            for r in combo["ingredients"]
        )
        detail = tools.reviewed_menu_detail(cond, combo["combo_id"])
        if has_wheat:
            assert detail is None, combo["combo_id"]
            blocked += 1
            continue
        if detail is None:
            continue  # excluded for another reason (e.g. allergy status rules)
        opened += 1
        for row in detail["ingredients"]:
            if row["ingredient_id"] in detail["product_check_ids"]:
                assert row["allergen_ingredients"] is None
            else:
                assert "밀" not in row["allergen_ingredients"], (combo["combo_id"], row)
    assert opened and blocked
