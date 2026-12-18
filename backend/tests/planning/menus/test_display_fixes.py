"""Display fixes of converted menus (#386): names, duplicates, step text, allergens."""

from collections import Counter

import pytest
from conftest import base_conditions

from app.planning.catalog import is_data_reviewed, load_catalog
from app.planning.display_fixes import (
    CUT_WORDS,
    DUPLICATES,
    HELD,
    NAMES,
    STEP_FIXES,
    TYPOS,
    _fix_typos,
)
from app.planning.menu_tools import R3MenuTools

STATUSES = ("candidate", "testing", "verified")


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(include_imported=True)


def _reviewed(catalog, **kwargs):
    return [m for m in catalog.published(STATUSES, **kwargs) if is_data_reviewed(m)]


def test_fixed_menus_keep_their_data_review(catalog):
    """The fixes run after the reviews are matched, so no menu loses its review."""
    menus = {m["combo_id"]: m for m in _reviewed(catalog, include_duplicates=True)}
    assert len(menus) == 910  # 709 + 27 (#406 re-review) + 51 + 48 soups + 75 dinners (#417)
    for combo_id, name in NAMES.items():
        assert menus[combo_id]["name"] == name


def test_reviewed_menus_have_no_broken_or_repeated_name(catalog):
    names = [m["name"] for m in _reviewed(catalog)]
    assert not [n for n in names if ".." in n or "복음" in n or n != " ".join(n.split())]
    counts = Counter("".join(n.split()) for n in names)
    assert not [n for n, count in counts.items() if count > 1]


def test_a_hidden_duplicate_is_not_listed_but_still_opens(catalog):
    listed = {m["combo_id"] for m in _reviewed(catalog)}
    tools = R3MenuTools(catalog, reviewed_menus=True)
    for hidden, kept in DUPLICATES.items():
        assert hidden not in listed
        assert kept in listed
        menu = catalog.get(hidden, catalog.latest_version(hidden))
        if menu["menu_class"]["course"] == "main":
            # A dinner job waiting with the hidden menu can still finish.
            assert tools._current_combo(hidden, menu["version"])


def test_a_recipe_that_cannot_be_finished_is_not_listed_but_still_opens(catalog):
    listed = {m["combo_id"] for m in _reviewed(catalog)}
    tools = R3MenuTools(catalog, reviewed_menus=True)
    for held in HELD:
        assert held not in listed
        menu = catalog.get(held, catalog.latest_version(held))
        if menu["menu_class"]["course"] == "main":
            assert tools._current_combo(held, menu["version"])


def test_a_step_fix_shows_in_the_recipe_and_its_guide(catalog):
    """A fix that matches nothing, or a guide left on the old text, is a stale record."""
    for combo_id, fixes in STEP_FIXES.items():
        menu = catalog.get(combo_id, catalog.latest_version(combo_id))
        steps = menu["common_steps"] + menu["finishes"]["adult"] + menu["finishes"]["child"]
        text = " ".join(s["text"] for s in steps)
        assert all(right in text for _, right in fixes), combo_id
        assert menu["guide"], combo_id


def test_step_text_has_no_line_break_or_doubled_period(catalog):
    for menu in _reviewed(catalog, include_duplicates=True):
        for step in menu["common_steps"] + menu["finishes"]["adult"] + menu["finishes"]["child"]:
            assert "\n" not in step["text"]
            assert not step["text"].endswith("..")


def test_no_listed_text_keeps_a_known_typo_or_a_cut_word(catalog):
    texts = [
        text
        for menu in _reviewed(catalog, include_duplicates=True)
        if menu["combo_id"].startswith("F")
        for text in (
            menu["name"],
            *(row["name"] for row in menu["ingredients"]),
            *(step["text"] for step in menu["common_steps"]),
        )
    ]
    cuts = [word.replace("|", " ") for word in CUT_WORDS if word in ("떡갈|비", "소시|지에")]
    assert len(cuts) == 2
    assert not [(w, t) for w in (*TYPOS, *cuts) for t in texts if w in t]


def test_word_fixes_leave_longer_words_alone():
    assert _fix_typos("갈은 소고기를 채에 내린다") == "간 소고기를 체에 내린다"
    assert _fix_typos("젓갈은 야채에 넣는다") == "젓갈은 야채에 넣는다"


def test_la_galbi_is_spelled_one_way_where_a_parent_reads_it(catalog):
    menu = catalog.get("F0468", catalog.latest_version("F0468"))
    texts = [menu["name"], *(r["name"] for r in menu["ingredients"])]
    texts += [s["text"] for s in menu["common_steps"]]
    assert sum("LA갈비" in text for text in texts) == 4
    assert not [text for text in texts if "L.A" in text]
    # A household that already excluded it under the source spelling is still matched.
    assert catalog.id_for_name("L.A갈비") == "fs_c99a0e46c1"


def test_one_food_spelled_two_ways_has_the_same_allergens(catalog):
    codes = {}
    for iid, item in catalog.ingredients.items():
        if iid.startswith("fs_"):
            key = "".join(item["name"].split())
            codes.setdefault(key, set()).add(catalog.ingredient_allergens(iid))
    assert not {name: found for name, found in codes.items() if len(found) > 1}


def test_sulfite_family_does_not_get_cocktail_shrimp(catalog):
    """F0028 uses 칵테일새우; only the spelling 칵테일 새우 carried the sulfite code."""
    tools = R3MenuTools(catalog, reviewed_menus=True)
    conditions = base_conditions(challenge=None, allergies=["아황산류"])
    rejected = {
        row["menu_id"]: {issue["code"] for issue in row["issues"]}
        for row in tools.rank_menus(conditions)["rejected"]
    }
    assert "allergen_hit" in rejected["F0028"]


def test_sides_still_come_with_a_hidden_main_and_never_hide_in_them(catalog):
    result = R3MenuTools(catalog).recommend_sides(base_conditions(challenge=None), "F0775")
    assert result["status"] == "ok"
    shown = {row["menu_id"] for rows in result["options"].values() for row in rows}
    assert shown and not shown & DUPLICATES.keys()
