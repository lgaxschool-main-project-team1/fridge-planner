"""Among otherwise equal menus, everyday home dishes come first."""

import pytest
from conftest import base_conditions

from app.planning.catalog import PANTRY, SAME_FOOD, load_catalog
from app.planning.menu_tools import SCORE_VERSION, R3MenuTools, _stock_of, _stock_split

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


def with_stock(*ids, **over):
    stock = [{"ingredient_id": i, "present": True} for i in ids]
    return TOOLS.rank_menus(conditions(**over), stock=stock)["candidates"]


@pytest.mark.parametrize("fridge", [["egg"], ["egg", "tofu"], ["egg", "onion", "carrot"]])
def test_home_dishes_come_before_a_rare_dish_with_few_ingredients(fridge):
    """바나나를 감싼 일본식 달걀말이 (F1073) led every fridge with an egg."""
    found = with_stock(*fridge)
    assert all(c["menu_id"].startswith("M") and c["stock_summary"]["have"] for c in found)


def test_the_same_food_under_another_id_counts_as_stock():
    """The fridge says 달걀, 오므라이스 (M00009) says 계란."""
    for present, place in ((True, "have"), (False, "missing")):
        split = _stock_split(
            CATALOG.get("M00009", CATALOG.latest_version("M00009")),
            TOOLS._conditions(conditions(), ()),
            {"egg": present},
        )
        assert "fs_01622928ec" in split[place]


def test_the_parents_own_answer_wins_over_the_same_food():
    assert _stock_of({"egg": True, "fs_01622928ec": False}, "fs_01622928ec") is False
    assert _stock_of({"fs_01622928ec": True}, "egg") is True
    assert _stock_of({"tofu": True}, "egg") is None


def test_same_food_and_seasoning_ids_exist_with_equal_allergens():
    for other, base in SAME_FOOD.items():
        a, b = CATALOG.ingredients[other], CATALOG.ingredients[base]
        assert a["allergens"] == b["allergens"], (a["name"], b["name"])
        assert base not in SAME_FOOD  # one step, no chains
    assert PANTRY <= CATALOG.ingredients.keys()


def test_imported_seasonings_are_not_photographed():
    """오므라이스 asked for a photo of 후춧가루, 잡채밥 asked for 다진마늘 on its own."""
    for menu_id, name in (("M00009", "후춧가루"), ("M00003", "다진마늘")):
        menu = TOOLS.rank_menus(conditions(), favorite_menu_ids=[menu_id])["candidates"][0]
        assert menu["menu_id"] == menu_id
        assert name not in [row["name"] for row in menu["photo_targets"]]
        assert next(r for r in menu["manual_ingredients"] if r["name"] == name)["pantry"] is True


def test_no_home_dish_asks_for_a_photo_of_a_basic_seasoning():
    basic = ("간장", "후추", "후춧", "소금", "설탕")
    for menu_id in sorted({c["combo_id"] for c in TOOLS._offerable()}):
        if menu_id.startswith("M"):
            found = TOOLS.rank_menus(conditions(), favorite_menu_ids=[menu_id])["candidates"]
            menu = next((c for c in found if c["menu_id"] == menu_id), None)
            for row in menu["photo_targets"] if menu else ():
                name = row["name"].replace("깨소금", "")  # ground sesame, not salt
                assert not any(word in name for word in basic), (menu_id, name)
