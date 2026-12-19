"""Among otherwise equal menus, everyday home dishes come first."""

import pytest
from conftest import base_conditions

from app.planning.catalog import load_catalog
from app.planning.menu_tools import SCORE_VERSION, R3MenuTools

CATALOG = load_catalog(include_imported=True)
TOOLS = R3MenuTools(CATALOG, reviewed_menus=True)


def ids(conditions, **kwargs):
    return [c["menu_id"] for c in TOOLS.rank_menus(conditions, **kwargs)["candidates"]]


def conditions(**over):
    return base_conditions(challenge={}, allergies=[], product_labels={}, **over)


@pytest.mark.parametrize("children", [0, 1])
def test_a_new_family_gets_home_dishes_first(children):
    found = ids(conditions(servings={"adults": 2, "children": children}))
    assert len(found) == 3 and all(i.startswith("M") for i in found)


def test_favorites_recent_dinners_and_stock_still_come_before_it():
    assert ids(conditions(), favorite_menu_ids=["F0040"])[0] == "F0040"
    first = ids(conditions())[0]
    assert first not in ids(conditions(), recent_menu_ids=[first])
    menu = CATALOG.get("F0040", CATALOG.latest_version("F0040"))
    stock = [{"ingredient_id": i["ingredient_id"], "present": True} for i in menu["ingredients"]]
    ready = TOOLS.rank_menus(conditions(), stock=stock)["candidates"]
    assert "F0040" in [c["menu_id"] for c in ready]


@pytest.mark.parametrize("version", [None, SCORE_VERSION])
def test_registered_allergies_still_exclude_home_dishes(version):
    egg = base_conditions(challenge={}, allergies=["알류"], product_labels={})
    found = ids(egg, score_version=version)
    assert found and "M00009" not in found  # 오므라이스
