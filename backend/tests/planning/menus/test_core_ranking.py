"""Fridge ranking by the ingredient that makes the dish (#501 follow-up).

Cases found by running real fridge names through the photo mapping and ``rank_menus``.
"""

import pytest
from conftest import base_conditions

from app.planning.catalog import load_catalog, same_food
from app.planning.menu_tools import (
    R3MenuTools,
    _core_ingredient,
    _stock_of,
    _stock_split,
    ingredient_kinds,
)
from app.tools.stock_scan_names import map_scanned_items

CATALOG = load_catalog(include_imported=True)
TOOLS = R3MenuTools(CATALOG, reviewed_menus=True)
SEED = {i: x["name"] for i, x in load_catalog().ingredients.items()}
EXTRA = {i: x["name"] for i, x in CATALOG.ingredients.items() if i not in SEED}


def menu(menu_id):
    return CATALOG.get(menu_id, CATALOG.latest_version(menu_id))


def photo(*names):
    """Names as Vision reads them, mapped the way the worker does (seed first)."""
    found = map_scanned_items([{"name": n, "status": "confirmed"} for n in names], SEED, EXTRA)
    assert not found["unmatched"], found["unmatched"]
    return [{"ingredient_id": r["ingredient_id"], "present": True} for r in found["recognized"]]


def top(*names):
    conditions = base_conditions(challenge={}, allergies=[], product_labels={})
    found = TOOLS.rank_menus(conditions, stock=photo(*names))["candidates"]
    return [c["menu_id"] for c in found]


@pytest.mark.parametrize(
    ("menu_id", "core"),
    [
        ("M00414", "fs_a7b16986fb"),  # 쇠고기덮밥 → 쇠고기, not 밥
        ("M00477", "fs_b6555d8ecf"),  # 참치죽 → 참치통조림, not 불린쌀
        ("M00452", "fs_7d680dc67a"),  # 새우죽 → 새우, not 쌀
        ("M00010", "potato"),  # 감자수제비 → 감자, not 밀가루
    ],
)
def test_a_dish_on_rice_or_flour_is_judged_by_what_it_is_named_after(menu_id, core):
    main = menu(menu_id)["menu_class"]["main_ingredient_id"]
    assert _core_ingredient(menu(menu_id), main) == core


def test_a_dish_named_after_a_missing_ingredient_goes_after():
    found = top("닭다리살", "감자", "당근", "양파", "대파")
    assert "M00414" not in found  # 쇠고기덮밥 without 쇠고기 was 2nd
    assert "F0461" in found  # 단호박닭꼬치 uses 3 of its 6: no longer behind 1-of-2 dishes


def test_a_flour_dish_with_its_vegetables_comes_back_first():
    assert top("감자", "애호박", "실파", "홍고추", "당근", "달걀", "양파")[0] == "M00010"


def test_one_food_counts_once():
    """제육불고기 lists 다진파 twice and 대파 once: one 대파, so 2/4 and not 4/6."""
    fridge = {r["ingredient_id"]: True for r in photo("돼지고기", "대파")}
    split = _stock_split(menu("M00242"), TOOLS._conditions(base_conditions(), ()), fridge)
    keys = [same_food(i) for part in split.values() for i in part]
    assert len(keys) == len(set(keys)) and len(split["have"]) == 2


def test_a_registered_cut_stands_for_the_plain_ingredient_one_way():
    assert _stock_of({"pork_shoulder": True}, "fs_68e53dd432") is True
    assert _stock_of({"pork_shoulder": False}, "fs_68e53dd432") is None
    assert _stock_of({"fs_68e53dd432": True}, "pork_shoulder") is None
    assert top("고등어 순살", "무", "대파")[0] == "M00156"  # 고등어무조림


def test_names_that_differ_only_by_spaces_are_one_food():
    assert same_food("fs_1cc5957038") == same_food("fs_ef11bc657e")  # 닭 가슴살·닭가슴살
    assert len(photo("닭가슴살")) == 1


def test_at_most_two_shown_menus_share_their_core_ingredient():
    found = top("시금치", "달걀", "당근", "양파", "어묵")
    cores = [
        same_food(_core_ingredient(menu(i), menu(i)["menu_class"]["main_ingredient_id"]))
        for i in found
    ]
    assert max(cores.count(c) for c in cores) <= 2


def test_an_egg_only_fridge_still_gets_egg_dishes():
    assert top("달걀")[:2] == ["M00097", "M00115"]  # 계란말이, 오믈렛


@pytest.mark.parametrize(
    ("menu_id", "core"),
    [
        ("F0227", "참치"),  # 새싹참치김밥: not 김 (one letter, and part of 김밥)
        ("F0923", "시금치"),  # 시금치 배 미음: not 배 (one letter)
        ("M195428", "두부"),  # 누드김밥: 김밥용김 is the dish word, so its protein
        ("F0666", "돼지고기 안심"),  # 오이냉국을 곁들인 오색쌈밥: 오이 is the side
        ("F1067", "양배추"),  # 양배추롤&참치두부쌈장: 참치·두부 are in the sauce
        ("M00272", "닭"),  # 닭고기콩나물덮밥: a one-letter protein still counts
    ],
)
def test_a_name_match_is_not_a_look_alike(menu_id, core):
    combo = menu(menu_id)
    picked = _core_ingredient(combo, combo["menu_class"]["main_ingredient_id"])
    assert next(r["name"] for r in combo["ingredients"] if r["ingredient_id"] == picked) == core


@pytest.mark.parametrize(
    "names",
    [
        ("계란", "양파", "마늘", "무", "당근", "감자", "대파", "돼지고기", "콩나물", "애호박"),
        ("계란", "고등어", "무", "양파", "대파", "두부", "시금치", "당근"),
        ("계란", "소고기", "양파", "당근", "시금치", "콩나물", "대파"),
    ],
)
def test_meat_or_fish_in_the_fridge_comes_before_egg_dishes(names):
    """계란말이 2/2 topped every fridge that also had 돼지고기·고등어·소고기."""
    kinds = ingredient_kinds()
    first = top(*names)[0]
    core = _core_ingredient(menu(first), menu(first)["menu_class"]["main_ingredient_id"])
    assert kinds.get(core) in {"육류", "가공육", "생선", "해산물"}, (first, core)


def test_a_tuna_can_counts_as_the_tuna_recipes_use():
    """참치캔 in the photo was not the 참치 (통조림) of 참치죽: only egg dishes came out."""
    assert same_food("fs_048ecca29e") == same_food("fs_b6555d8ecf")
    first = top("참치캔", "김치", "양파", "대파", "달걀")[0]
    core = _core_ingredient(menu(first), menu(first)["menu_class"]["main_ingredient_id"])
    assert same_food(core) == same_food("fs_b6555d8ecf"), first


def _core_of(menu_id):
    return same_food(
        _core_ingredient(menu(menu_id), menu(menu_id)["menu_class"]["main_ingredient_id"])
    )


def test_meat_takes_first_place_but_a_complete_egg_dish_still_shows():
    """R2 #506 review: 계란말이 2/2 left the top 3 when 소고기 was in the fridge."""
    found = top("계란", "양파", "대파", "소고기")
    assert ingredient_kinds().get(_core_of(found[0])) in {"육류", "생선", "해산물", "가공육"}
    assert same_food("egg") in {_core_of(menu_id) for menu_id in found}


def test_fish_first_does_not_fill_every_place_with_thin_fish_dishes():
    """R2 #506 review: 고등어 1/4·2/8·3/12 took all three places."""
    found = top("계란", "양파", "당근", "시금치", "고등어")
    cores = [_core_of(menu_id) for menu_id in found]
    assert ingredient_kinds().get(cores[0]) == "생선"
    assert len(set(cores)) > 1
