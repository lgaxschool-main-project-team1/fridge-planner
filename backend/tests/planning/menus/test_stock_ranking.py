"""#348: the fridge decides. Only menus whose ingredients are all confirmed in the
fridge are candidates; when none can be made, near misses are listed apart."""

import copy

import pytest
from conftest import VERIFIED_EVIDENCE, make_catalog
from planning_helpers import confirmed_conditions

from app.planning.menu_tools import SCORE_VERSION, R3MenuTools

# Counted rows with 당근 as the challenge (seasoning and optional garnish left out):
C001_ROWS = ("chicken_thigh", "onion", "zucchini", "carrot")
C007_ROWS = ("noodle_wheat", "anchovy_stock", "egg", "carrot")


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
    assert all("stock" not in c for c in result["candidates"])


def test_only_menus_the_fridge_can_make_are_candidates(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS))
    assert ids(result["candidates"]) == ["C007"]
    assert result["almost"] == []
    stock = result["candidates"][0]["stock"]
    assert sorted(stock["have"]) == sorted(C007_ROWS)
    assert stock["missing"] == stock["unknown"] == []


def test_when_both_can_be_made_the_old_order_stays(two_menus):
    result = rank(two_menus, fridge(*set(C001_ROWS + C007_ROWS)))
    assert ids(result["candidates"]) == ["C001", "C007"]


def test_none_makeable_lists_near_misses_fewest_short_first(two_menus):
    stock = fridge("noodle_wheat", "anchovy_stock", "egg", "chicken_thigh", "onion")
    stock += fridge("zucchini", present=False)
    result = rank(two_menus, stock)
    assert result["candidates"] == []
    assert result["exhausted"] is False  # menus passed the filters; the fridge is short
    assert ids(result["almost"]) == ["C007", "C001"]
    c007, c001 = result["almost"]
    assert c007["stock"]["unknown"] == ["carrot"] and c007["stock"]["missing"] == []
    assert c001["stock"]["missing"] == ["zucchini"]


def test_nothing_confirmed_keeps_the_old_order(two_menus):
    for stock in ([], fridge("egg", "onion", present=None)):
        assert rank(two_menus, stock) == rank(two_menus)


def test_unknown_is_not_missing_but_not_confirmed_either(two_menus):
    assert ids(rank(two_menus, fridge(*C007_ROWS[:3]))["almost"]) == ["C007"]


def test_seasoning_alone_makes_nothing(two_menus):
    result = rank(two_menus, fridge("soy_sauce", "sugar", "garlic", "oil"))
    assert result["candidates"] == []


def test_stock_never_brings_back_a_filtered_menu(two_menus):
    result = rank(two_menus, fridge(*set(C001_ROWS + C007_ROWS)), excluded_ingredient_ids=["egg"])
    assert ids(result["candidates"]) == ["C001"]
    assert result["almost"] == []


def test_scored_order_uses_the_same_fridge_rule(two_menus):
    result = rank(two_menus, fridge(*C007_ROWS), score_version=SCORE_VERSION)
    assert ids(result["candidates"]) == ["C007"]
    assert "stock" in result["scoring"]["inputs"]


@pytest.mark.parametrize(
    "rows",
    [
        fridge("egg") + fridge("egg", present=False),
        [{"ingredient_id": "egg", "present": "yes"}],
    ],
)
def test_bad_stock_rows_are_refused(two_menus, rows):
    with pytest.raises(ValueError):
        rank(two_menus, rows)
