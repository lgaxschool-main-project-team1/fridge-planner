"""Sides that go with a main (menu-basket S5): one per missing meal place."""

import pytest
from conftest import base_conditions, make_catalog
from test_menu_list import reviewed

from app.planning.child_split import child_split_status
from app.planning.menu_tools import R3MenuTools

# combo_id → (course, role, main_ingredient, cooking_method) for the test.
CLASSES = {
    "C001": ("main", "main", "고기", "볶음"),
    "C002": ("main", "soup", "고기", "국·탕"),
    "C003": ("side", "soup", "채소", "국·탕"),
    "C004": ("side", "soup", "채소", "국·탕"),
    "C005": ("side", "side", "채소", "볶음"),
    "C006": ("side", "side", "채소", "무침·나물"),
    "C007": ("side", "kimchi", "채소", "기타"),
    "C008": ("side", "side", "고기", "조림"),  # 밑반찬-like: a side but not a 채소 부찬
}


def cond(**over):
    return base_conditions(**{"challenge": None, **over})


@pytest.fixture
def seed_tools(tmp_path, seed):
    combos = reviewed(seed.combos)
    for combo in combos:
        if combo["combo_id"] in CLASSES:
            course, role, main, method = CLASSES[combo["combo_id"]]
            combo["menu_class"] = {
                "course": course,
                "role": role,
                "main_ingredient": main,
                "cooking_method": method,
            }
    return R3MenuTools(make_catalog(tmp_path, combos)), combos


def eligible(combos, role, main=None):
    """Seed menus of a place that a household with a child can get, by name."""
    rows = [
        c
        for c in combos
        if c["combo_id"] in CLASSES
        and CLASSES[c["combo_id"]][0] == "side"
        and CLASSES[c["combo_id"]][1] == role
        and (main is None or CLASSES[c["combo_id"]][2] == main)
        and child_split_status(c) != "pending"
    ]
    # The ranking in recommend_sides: a side unlike the main (C001: 고기·볶음) first.
    return sorted(
        rows,
        key=lambda c: (
            CLASSES[c["combo_id"]][2] == "고기",
            CLASSES[c["combo_id"]][3] == "볶음",
            c["name"],
            c["combo_id"],
        ),
    )


def test_one_side_per_place_in_meal_order(seed_tools):
    tools, combos = seed_tools
    result = tools.recommend_sides(cond(), "C001")
    assert result["status"] == "ok"
    places = [s["place"] for s in result["sides"]]
    assert places == [p for p in ("soup", "vegetable", "kimchi") if p in places]
    assert len(places) == len(set(places)) <= 3
    picked = {s["place"]: s["menu_id"] for s in result["sides"]}
    for place, role, main in (("soup", "soup", None), ("vegetable", "side", "채소")):
        rows = eligible(combos, role, main)
        if rows:
            assert picked[place] == rows[0]["combo_id"]  # unlike the main, then name
    assert "C008" not in picked.values()  # a non-vegetable side fills no place


def test_a_soup_main_gets_no_soup_side(seed_tools):
    tools, _ = seed_tools
    result = tools.recommend_sides(cond(), "C002")
    assert "soup" not in [s["place"] for s in result["sides"]]


def test_a_staple_soup_main_gets_no_soup_side(seed_tools):
    """면상: 떡국·국수 replace rice and 국, so no 국 is offered beside them."""
    tools, _ = seed_tools
    main = next(c for c in tools.catalog.combos if c["combo_id"] == "C001")
    main["name"], main["cooking_type"] = "미역 떡국", "국"
    assert "soup" not in [s["place"] for s in tools.recommend_sides(cond(), "C001")["sides"]]


def test_places_already_in_the_basket_are_skipped(seed_tools):
    tools, combos = seed_tools
    soup = eligible(combos, "soup")[0]["combo_id"]
    result = tools.recommend_sides(cond(), "C001", basket_menu_ids=[soup])
    ids = [s["menu_id"] for s in result["sides"]]
    assert soup not in ids
    assert "soup" not in [s["place"] for s in result["sides"]]


def test_rejected_menus_fall_back_to_the_next_in_the_place(seed_tools):
    tools, combos = seed_tools
    vegetables = eligible(combos, "side", "채소")
    if len(vegetables) < 2:
        pytest.skip("seed has one eligible vegetable side")
    first, second = vegetables[0]["combo_id"], vegetables[1]["combo_id"]
    result = tools.recommend_sides(cond(), "C001", rejected_menu_ids=[first])
    picked = {s["place"]: s["menu_id"] for s in result["sides"]}
    assert picked["vegetable"] == second


def test_a_favorite_breaks_ties_but_not_a_better_match(seed_tools):
    tools, combos = seed_tools
    vegetables = eligible(combos, "side", "채소")
    if len(vegetables) < 2:
        pytest.skip("seed has one eligible vegetable side")
    best, last = vegetables[0]["combo_id"], vegetables[-1]["combo_id"]
    result = tools.recommend_sides(cond(), "C001", favorite_menu_ids=[last])
    picked = {s["place"]: s for s in result["sides"]}
    assert picked["vegetable"]["menu_id"] == best  # C006 무침 beats the favorite C005 볶음
    options = {i["menu_id"]: i for i in result["options"]["vegetable"]}
    assert options[last]["favorite"]


def test_pending_child_split_is_never_offered_to_a_household_with_a_child(seed_tools):
    tools, combos = seed_tools
    pending = {c["combo_id"] for c in combos if child_split_status(c) == "pending"}
    result = tools.recommend_sides(cond(), "C001")
    assert not pending & {s["menu_id"] for s in result["sides"]}


def test_allergy_filters_apply(seed_tools):
    tools, _ = seed_tools
    plain = {s["menu_id"] for s in tools.recommend_sides(cond(), "C001")["sides"]}
    allergic = tools.recommend_sides(cond(allergies=["대두"]), "C001")
    listed = {i["menu_id"] for i in tools.menu_list(cond(allergies=["대두"]))["items"]}
    assert {s["menu_id"] for s in allergic["sides"]} <= listed
    assert plain  # the seed gives at least one side without allergies


@pytest.mark.parametrize("main", ["C003", "C999"])
def test_a_side_or_unknown_menu_is_not_a_main(seed_tools, main):
    tools, _ = seed_tools
    assert tools.recommend_sides(cond(), main)["status"] == "main_not_found"


def test_a_held_side_is_not_offered(seed_tools):
    tools, _ = seed_tools
    held = tools.recommend_sides(cond(), "C001")["sides"][0]["menu_id"]
    side = next(c for c in tools.catalog.combos if c["combo_id"] == held)
    side["menu_class"]["dinner"] = False

    result = tools.recommend_sides(cond(), "C001")
    assert held not in {s["menu_id"] for s in result["sides"]}
    assert all(held != s["menu_id"] for rows in result["options"].values() for s in rows)


def test_a_held_main_is_not_found(seed_tools):
    tools, _ = seed_tools
    main = next(c for c in tools.catalog.combos if c["combo_id"] == "C001")
    main["menu_class"]["dinner"] = False
    assert tools.recommend_sides(cond(), "C001")["status"] == "main_not_found"


def test_a_side_like_the_main_comes_after_one_that_differs(seed_tools):
    """학교급식법 시행규칙·교육부 기본계획: different main ingredient and cooking method first."""
    tools, _ = seed_tools
    result = tools.recommend_sides(cond(), "C001")
    for place, options in result["options"].items():
        keys = [
            tuple(
                code not in item["match"]
                for code in (
                    "challenge_vegetable",
                    "other_main_ingredient",
                    "other_cooking_method",
                )
            )
            for item in options
        ]
        assert keys == sorted(keys), place
        assert (
            options[0]["menu_id"]
            == next(s for s in result["sides"] if s["place"] == place)["menu_id"]
        )


def _lunch_like(combos, ids):
    items = [
        {"main_category": c["main_category"], "cooking_type": c["cooking_type"]}
        for c in combos
        if c["combo_id"] in ids
    ]
    return {"status": "ok", "items": items}


def test_a_side_overlapping_lunch_is_not_offered(seed_tools):
    """#344 review (R6): the A8/A9 meal_overlap rule applies here too."""
    tools, combos = seed_tools
    vegetables = [c["combo_id"] for c in eligible(combos, "side", "채소")]
    assert vegetables, "seed needs a vegetable side"
    lunch = _lunch_like(combos, vegetables[:1])
    after = tools.recommend_sides(cond(school_meal=lunch), "C001")
    offered = [i["menu_id"] for items in after["options"].values() for i in items]
    assert vegetables[0] not in offered
    for side in offered:
        recheck = tools.recheck_plan(side, 1, cond(school_meal=lunch), [])
        assert "meal_overlap" not in {i["code"] for i in recheck.get("issues") or []}, side


def test_a_place_with_only_overlapping_sides_stays_empty(seed_tools):
    tools, combos = seed_tools
    vegetables = [c["combo_id"] for c in eligible(combos, "side", "채소")]
    lunch = _lunch_like(combos, vegetables)
    after = tools.recommend_sides(cond(school_meal=lunch), "C001")
    assert "vegetable" not in {s["place"] for s in after["sides"]}
    assert "vegetable" not in after["options"]


def test_an_unmapped_lunch_does_not_drop_sides(seed_tools):
    tools, _ = seed_tools
    before = tools.recommend_sides(cond(), "C001")["sides"]
    lunch = {"status": "mapping_failed", "items": []}
    assert tools.recommend_sides(cond(school_meal=lunch), "C001")["sides"] == before


def test_challenge_counts_only_when_the_main_lacks_it(seed_tools):
    tools, combos = seed_tools
    main = next(c for c in combos if c["combo_id"] == "C001")
    in_main = main["ingredients"][0]["name"]
    result = tools.recommend_sides(cond(challenge={"vegetable": in_main}), "C001")
    for options in result["options"].values():
        assert all("challenge_vegetable" not in item["match"] for item in options)
