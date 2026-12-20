"""#348·#351: confirmed fridge stock in recommendations.

Default ``bonus`` (P2): the same candidates, menus using more confirmed ingredients
first. ``ready_only`` (comparison arm): only menus whose ingredients are all confirmed.
"""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import SCORE_VERSION, R3MenuTools

# Counted rows with 당근 as the challenge (seasoning and optional garnish left out):
C001_ROWS = ("chicken_thigh", "onion", "zucchini", "carrot")
C007_ROWS = ("noodle_wheat", "anchovy_stock", "egg", "carrot")
BOTH = tuple(sorted(set(C001_ROWS + C007_ROWS)))


@pytest.fixture
def two_menus(tmp_path, seed):
    combos = [copy.deepcopy(c) for c in seed.combos]
    for combo in combos:
        if combo["combo_id"] in ("C001", "C007"):
            combo["status"] = "verified"
            combo["verification"] = dict(VERIFIED_EVIDENCE)
            combo["time"]["measured"] = True
    return make_catalog(tmp_path, combos)


def rank(catalog, stock=None, **kw):
    conditions = confirmed_conditions(catalog, challenge={"vegetable": "당근"})
    return R3MenuTools(catalog).rank_menus(conditions, stock=stock, **kw)


def ids(items):
    return [c["menu_id"] for c in items]


def fridge(*iids, present=True):
    return [{"ingredient_id": iid, "present": present} for iid in iids]


def test_without_stock_nothing_changes(two_menus):
    result = rank(two_menus)
    assert ids(result["candidates"]) == ["C001", "C007"]
    assert "almost" not in result
    assert all("stock" not in c and "stock_ready" not in c for c in result["candidates"])


@pytest.mark.parametrize("mode", ["bonus", "ready_only"])
def test_nothing_confirmed_keeps_the_old_order(two_menus, mode):
    for stock in ([], fridge("egg", "onion", present=None)):
        assert rank(two_menus, stock, stock_mode=mode) == rank(two_menus)


# --- bonus (P2, default) ---


def test_bonus_keeps_the_candidates_and_puts_confirmed_stock_first(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS[:2]))  # C007 half confirmed
    assert ids(result["candidates"]) == ["C007", "C001"]
    assert "almost" not in result
    c007, c001 = result["candidates"]
    assert c007["stock_ready"] is False and c007["stock"]["unknown"] == ["egg", "carrot"]
    assert c001["stock"]["have"] == []


def test_bonus_marks_menus_with_everything_confirmed(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS))
    assert [c["stock_ready"] for c in result["candidates"]] == [True, False]


def test_bonus_breaks_equal_share_by_explicit_missing_count(two_menus):
    # C001 known to lack two rows, C007 all unknown: neither has confirmed stock.
    result = rank(two_menus, fridge("chicken_thigh", "onion", present=False))
    assert ids(result["candidates"]) == ["C007", "C001"]
    assert result["candidates"][1]["stock"]["missing"] == ["chicken_thigh", "onion"]


@pytest.mark.parametrize("prefs", [{"favorite_menu_ids": ["C001"]}, {"recent_menu_ids": ["C007"]}])
def test_stock_precedes_preferences_and_splits_missing_from_unknown(two_menus, prefs):
    stock = fridge("noodle_wheat", "anchovy_stock") + fridge("egg", present=False)
    first, second = rank(two_menus, stock, **prefs)["candidates"]
    assert first["menu_id"] == "C007"
    assert (first["stock_tier"], second["stock_tier"]) == (0, 1)
    assert first["stock_summary"] == {
        "have": 2,
        "total": 4,
        "missing_names": [two_menus.ingredients["egg"]["name"]],
        "unknown_count": 1,
    }


def test_equal_tiers_keep_preferences(two_menus):
    items = rank(two_menus, fridge(*BOTH), favorite_menu_ids=["C007"])["candidates"]
    assert ids(items) == ["C007", "C001"]
    assert [item["stock_tier"] for item in items] == [0, 0]


def test_family_then_share_before_top_three():
    from app.planning.menu_tools import _stock_order

    def candidate(name, have, unknown, confirmed=True):
        return {
            "menu_id": name,
            "family_confirmed": confirmed,
            "is_new": name != "favorite",
            "stock": {"have": list(range(have)), "unknown": list(range(unknown)), "missing": []},
        }

    items = [
        candidate("favorite", 1, 2),
        candidate("unconfirmed", 3, 0, False),
        candidate("half", 1, 1),
        candidate("two-thirds", 4, 2),
        candidate("half-more-unknown", 2, 2),
    ]
    assert ids(_stock_order(items, set(), {})[:3]) == ["two-thirds", "half", "half-more-unknown"]


# --- yesterday's dinner (#464, R5 2026-12-18) ---


@pytest.mark.parametrize("stock", [None, "C007_ready"])
def test_yesterday_only_fills_an_empty_place(two_menus, stock):
    # C007 is the better stock match and a favorite, yet yesterday's dinner goes last.
    fridge_rows = fridge(*C007_ROWS) if stock else None
    items = rank(two_menus, fridge_rows, favorite_menu_ids=["C007"], yesterday_menu_ids=["C007"])[
        "candidates"
    ]
    assert ids(items) == ["C001", "C007"]
    if stock:
        assert items[1]["stock_tier"] > items[0]["stock_tier"]


def test_yesterday_alone_is_still_offered(two_menus):
    # No other candidate: yesterday's dinner fills the place rather than leaving none.
    items = rank(two_menus, yesterday_menu_ids=["C001", "C007"])["candidates"]
    assert ids(items) == ["C001", "C007"]


def test_yesterday_stays_out_of_the_top_three_and_after_family_resort():
    from app.planning.menu_tools import _stock_order

    def candidate(name, have, confirmed=True):
        return {
            "menu_id": name,
            "family_confirmed": confirmed,
            "is_new": True,
            "stock": {"have": list(range(have)), "unknown": list(range(4 - have)), "missing": []},
        }

    items = [
        candidate("yesterday", 4),
        candidate("a", 3),
        candidate("b", 2),
        candidate("unconfirmed", 1, False),
        candidate("c", 1),
    ]
    top = _stock_order(items, set(), {}, frozenset({"yesterday"}))[:3]
    assert ids(top) == ["a", "b", "c"]
    tiers = {item["menu_id"]: item["stock_tier"] for item in items}
    assert tiers["yesterday"] > max(v for k, v in tiers.items() if k != "yesterday")


def test_without_yesterday_nothing_changes(two_menus):
    stock = fridge(*C007_ROWS)
    assert rank(two_menus, stock, yesterday_menu_ids=[]) == rank(two_menus, stock)


def test_bonus_with_the_score_order(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS), score_version=SCORE_VERSION)
    assert ids(result["candidates"])[0] == "C007"
    assert "stock" in result["scoring"]["inputs"]


def test_bonus_ranks_a_menu_with_nothing_to_count_as_ready():
    from app.planning.menu_tools import _stock_share

    item = {"stock": {"have": [], "missing": [], "unknown": []}}
    assert _stock_share(item) == 1


# --- ready_only (comparison arm) ---


def test_ready_only_keeps_menus_the_fridge_can_make(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS), stock_mode="ready_only")
    assert ids(result["candidates"]) == ["C007"]
    assert result["almost"] == []


def test_ready_only_with_both_makeable_keeps_the_old_order(two_menus):
    result = rank(two_menus, fridge(*BOTH), stock_mode="ready_only")
    assert ids(result["candidates"]) == ["C001", "C007"]


def test_ready_only_lists_near_misses_when_none_is_makeable(two_menus):
    stock = fridge("noodle_wheat", "anchovy_stock", "egg", "chicken_thigh", "onion")
    stock += fridge("zucchini", present=False)
    result = rank(two_menus, stock, stock_mode="ready_only")
    assert result["candidates"] == []
    assert result["exhausted"] is False  # menus passed the filters; the fridge is short
    assert ids(result["almost"]) == ["C007", "C001"]
    c007, c001 = result["almost"]
    assert c007["stock"]["unknown"] == ["carrot"] and c007["stock"]["missing"] == []
    assert c001["stock"]["missing"] == ["zucchini"]


# --- both ---


@pytest.mark.parametrize("mode", ["bonus", "ready_only"])
def test_seasoning_is_left_out(two_menus, mode):
    result = rank(two_menus, fridge("soy_sauce", "sugar", "garlic", "oil"), stock_mode=mode)
    assert all(not c["stock"]["have"] for c in result["candidates"])


@pytest.mark.parametrize("mode", ["bonus", "ready_only"])
def test_stock_never_brings_back_a_filtered_menu(two_menus, mode):
    result = rank(two_menus, fridge(*BOTH), excluded_ingredient_ids=["egg"], stock_mode=mode)
    assert ids(result["candidates"]) == ["C001"]


@pytest.mark.parametrize(
    "rows, mode",
    [
        (fridge("egg") + fridge("egg", present=False), "bonus"),
        ([{"ingredient_id": "egg", "present": "yes"}], "bonus"),
        (fridge("egg"), "filter"),
    ],
)
def test_bad_input_is_refused(two_menus, rows, mode):
    with pytest.raises(ValueError):
        rank(two_menus, rows, stock_mode=mode)


def test_a_menu_without_its_main_ingredient_goes_after():
    """#501 R2: 새우죽 (새우 unknown) won on 2/3 over 불고기 with fewer counted rows."""
    from app.planning.menu_tools import _stock_order

    def candidate(name, have, unknown):
        return {
            "menu_id": name,
            "family_confirmed": True,
            "is_new": True,
            "stock": {"have": have, "unknown": unknown, "missing": []},
        }

    items = [
        candidate("shrimp_porridge", ["onion", "carrot"], ["shrimp"]),
        candidate("bulgogi", ["beef", "onion"], ["pear", "zucchini"]),
        candidate("rice_dish", ["egg"], ["fs_8ca534dba1"]),  # 쌀: a staple, never "off"
    ]
    mains = {"shrimp_porridge": "shrimp", "bulgogi": "beef", "rice_dish": "fs_8ca534dba1"}
    order = ids(_stock_order(items, set(), {}, mains=mains))
    # Without the rule 새우죽 (2/3) would be first; the rice dish stays among the others.
    assert order[-1] == "shrimp_porridge" and set(order[:2]) == {"bulgogi", "rice_dish"}
