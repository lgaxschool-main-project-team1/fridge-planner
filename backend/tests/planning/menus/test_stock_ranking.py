"""#348 proposal P1: menus with more of their ingredients in the fridge come first."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import R3MenuTools

# Non-seasoning rows with 당근 as the challenge:
# C001 chicken_thigh·onion·zucchini·carrot, C007 noodle_wheat·anchovy_stock·egg·carrot.
C007_ROWS = ("noodle_wheat", "anchovy_stock", "egg")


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


def ids(result):
    return [c["menu_id"] for c in result["candidates"]]


def have(*iids, present=True):
    return [{"ingredient_id": iid, "present": present} for iid in iids]


def test_without_stock_nothing_changes(two_menus):
    result = rank(two_menus)
    assert ids(result) == ["C001", "C007"]
    assert all("stock" not in c for c in result["candidates"])


def test_the_menu_with_more_in_the_fridge_comes_first(two_menus):
    result = rank(two_menus, have(*C007_ROWS))
    assert ids(result) == ["C007", "C001"]
    c007 = result["candidates"][0]["stock"]
    assert sorted(c007["have"]) == sorted(C007_ROWS)
    assert c007 == {"have": c007["have"], "missing": [], "unknown": ["carrot"]}


def test_unknown_is_not_missing(two_menus):
    # Nothing listed: every row is unknown and the old order stays.
    result = rank(two_menus, [])
    assert ids(result) == ["C001", "C007"]
    assert result["candidates"][0]["stock"]["missing"] == []
    # A row known to be missing sends that menu after one with only unknowns.
    assert ids(rank(two_menus, have("chicken_thigh", present=False))) == ["C007", "C001"]
    assert ids(rank(two_menus, have("chicken_thigh", present=None))) == ["C001", "C007"]


def test_seasoning_is_left_out(two_menus):
    result = rank(two_menus, have("soy_sauce", "sugar", "garlic", "oil"))
    assert ids(result) == ["C001", "C007"]
    assert all(not c["stock"]["have"] for c in result["candidates"])


def test_stock_never_brings_back_a_filtered_menu(two_menus):
    result = rank(two_menus, have(*C007_ROWS), excluded_ingredient_ids=["egg"])
    assert ids(result) == ["C001"]


def test_scored_order_also_puts_stock_first(two_menus):
    from app.planning.menu_tools import SCORE_VERSION

    result = rank(two_menus, have(*C007_ROWS), score_version=SCORE_VERSION)
    assert ids(result) == ["C007", "C001"]
    assert "stock" in result["scoring"]["inputs"]


@pytest.mark.parametrize(
    "rows",
    [
        have("egg") + have("egg", present=False),
        [{"ingredient_id": "egg", "present": "yes"}],
    ],
)
def test_bad_stock_rows_are_refused(two_menus, rows):
    with pytest.raises(ValueError):
        rank(two_menus, rows)
