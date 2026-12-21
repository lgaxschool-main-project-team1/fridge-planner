"""Menu facts (#316): role, cuisine and vegetable form, as list fields and filters."""

import copy
import json
import re

import pytest
from conftest import base_conditions, make_catalog
from test_menu_list import reviewed

from app.planning import catalog as catalog_module
from app.planning import menu_class
from app.planning.catalog import CatalogError, content_hash
from app.planning.menu_class import attach_menu_classes
from app.planning.menu_tools import R3MenuTools


def _record(combo, **over):
    return {
        "combo_id": combo["combo_id"],
        "version": combo["version"],
        "content_sha256": content_hash(combo),
        "method": "ai_estimate",
        "model": "model",
        "date": "2026-12-08",
        "source_category": "반찬",
        "cuisine": "한식",
        "vegetables": [
            {"ingredient_id": "zucchini", "form": "cut", "position": "mixed", "step": 1}
        ],
        "stock_only_ids": ["onion"],
        **over,
    }


def _classified(seed, **over):
    combos = reviewed(seed.combos[:2])
    records = [_record(combos[0], **over)]
    attach_menu_classes(combos, records, {("C001", 1): content_hash(combos[0])})
    return combos


def test_list_shows_and_filters_the_facts(tmp_path, seed):
    tools = R3MenuTools(make_catalog(tmp_path, _classified(seed)))
    conditions = base_conditions(challenge=None)

    items = {i["menu_id"]: i for i in tools.menu_list(conditions)["items"]}
    c001 = items["C001"]
    # Chicken is the heaviest non-seasoning row: protein → 메인; name says 볶음.
    assert (c001["course"], c001["role"], c001["cooking_method"]) == ("main", "main", "볶음")
    assert (c001["main_ingredient"], c001["keep"], c001["cuisine"]) == ("고기", False, "한식")
    assert items["C002"]["course"] is None  # not classified
    assert [i["menu_id"] for i in tools.menu_list(conditions, course="main")["items"]] == ["C001"]
    assert tools.menu_list(conditions, course="side")["status"] == "not_found"
    assert tools.menu_list(conditions, cooking_methods=["조림", "볶음"])["total"] == 1
    assert tools.menu_list(conditions, cooking_methods=["조림"])["status"] == "not_found"
    assert tools.menu_list(conditions, main_ingredients=["고기"], keep=False)["total"] == 1
    assert tools.menu_list(conditions, cuisine="한식")["total"] == 1
    for bad in (
        {"role": "dessert"},
        {"category": "dessert"},
        {"cuisine": "멕시코"},
        {"course": "dessert"},
        {"cooking_methods": ["튀김"]},
        {"main_ingredients": ["곡류"]},
    ):
        with pytest.raises(ValueError):
            tools.menu_list(conditions, **bad)


def test_search_category_keeps_roles_and_groups_side_dishes_before_paging(tmp_path, seed):
    combos = reviewed(seed.combos[:5])
    for combo, role in zip(combos, ("one_dish", "soup", "main", "kimchi", "side"), strict=True):
        combo["menu_class"] = {"role": role, "course": "main" if role == "one_dish" else "side"}
    tools = R3MenuTools(make_catalog(tmp_path, combos))
    conditions = base_conditions(challenge=None)
    for category in ("one_dish", "main", "soup"):
        result = tools.menu_list(conditions, category=category)
        assert [item["role"] for item in result["items"]] == [category]
    page = tools.menu_list(conditions, category="side", limit=1)
    assert (page["total"], page["next_offset"]) == (2, 1)
    sides = tools.menu_list(conditions, category="side")["items"]
    assert {item["role"] for item in sides} == {"side", "kimchi"}
    assert tools.menu_list(conditions, role="side")["total"] == 1


def test_detail_shows_how_each_vegetable_goes_in(tmp_path, seed):
    tools = R3MenuTools(make_catalog(tmp_path, _classified(seed)))
    detail = tools.reviewed_menu_detail(base_conditions(challenge=None), "C001")
    forms = {i["ingredient_id"]: i["vegetable_form"] for i in detail["ingredients"]}
    assert forms["zucchini"] == {"form": "cut", "position": "mixed", "step": 1}
    assert forms["onion"] == {"stock_only": True}
    assert forms["chicken_thigh"] is None


def test_changed_content_ignores_the_record(seed):
    combos = reviewed(seed.combos[:1])
    attach_menu_classes(combos, [_record(combos[0])], {("C001", 1): "sha256:other"})
    assert "menu_class" not in combos[0]


def test_new_version_ignores_the_old_record_without_failing(seed):
    """#336 R6: re-review raised the version and dropped the record's vegetable."""
    old = reviewed(seed.combos[:1])[0]
    record = _record(old)
    new = copy.deepcopy(old) | {"version": 2}
    new["ingredients"] = [r for r in new["ingredients"] if r["ingredient_id"] != "zucchini"]
    attach_menu_classes([new], [record], {("C001", 2): content_hash(new)})
    assert "menu_class" not in new


@pytest.mark.parametrize(
    "broken",
    [
        {"reviewed_by": "R3"},
        {"method": "ai_dual_review"},
        {"source_category": "디저트"},
        {"cuisine": None},
        {"main_ingredient_id": "tomato"},
        {"vegetables": [{"ingredient_id": "zucchini", "form": "sliced", "position": "mixed"}]},
        {"stock_only_ids": ["tomato"]},
    ],
)
def test_incomplete_or_person_records_stop_loading(seed, broken):
    combo = copy.deepcopy(seed.combos[0])
    with pytest.raises(CatalogError, match="menu_class"):
        attach_menu_classes([combo], [_record(combo, **broken)], {("C001", 1): content_hash(combo)})


def _combo(name, category, rows):
    ingredients = [
        {"ingredient_id": iid, "name": iid, "amount": {"unit": "g", "fixed": {"min": g, "max": g}}}
        for iid, g in rows
    ]
    return {"name": name, "ingredients": ingredients}, {"source_category": category}


KINDS = {"cod": "생선", "radish": "채소", "beef": "육류", "water": "물·육수", "soy": "양념·기름"}


@pytest.mark.parametrize(
    ("name", "category", "rows", "course", "role", "method"),
    [
        # Rule 1: one dish → main, whatever its ingredients.
        ("콩나물밥", "밥", [("radish", 200)], "main", "one_dish", "기타"),
        # Rule 2: 밑반찬 → side even with meat.
        ("소고기장조림", "반찬", [("beef", 300)], "side", "side", "조림"),
        # Rule 3: kimchi → side.
        ("깍두기", "반찬", [("radish", 500)], "side", "kimchi", "기타"),
        # Rule 4: 국&찌개 → side even with protein (#339 option A); main needs a check.
        (
            "대구지리탕",
            "국&찌개",
            [("cod", 150), ("radish", 100), ("water", 800)],
            "side",
            "soup",
            "국·탕",
        ),
        ("소고기 무국", "국&찌개", [("beef", 60), ("radish", 100)], "side", "soup", "국·탕"),
        # A name with 수제비 inside, not at the end, is not a staple.
        ("바지락수제비볶음", "반찬", [("radish", 100)], "side", "side", "볶음"),
        # Rule 5: main ingredient; water and seasoning never count.
        (
            "대구조림",
            "반찬",
            [("cod", 150), ("radish", 100), ("water", 800)],
            "main",
            "main",
            "조림",
        ),
        ("무조림", "반찬", [("radish", 200), ("soy", 300)], "side", "side", "조림"),
    ],
)
def test_course_rules(name, category, rows, course, role, method):
    combo, record = _combo(name, category, rows)
    got = menu_class.classify(combo, record, KINDS)
    assert (got["course"], got["role"], got["cooking_method"]) == (course, role, method)


def test_only_a_soup_type_staple_is_a_main():
    """떡국·수제비 are 주식 (K-FIND 면 및 만두류, 한국민족문화대백과 '면상'), not 국."""
    combo, record = _combo("미역 조랭이 떡국", "국&찌개", [("radish", 100)])
    got = menu_class.classify(combo | {"cooking_type": "국"}, record, KINDS)
    assert (got["course"], got["role"], got["cooking_method"]) == ("main", "one_dish", "국·탕")
    combo, record = _combo("알록달록 시금치 당근 수제비", "반찬", [("radish", 100)])
    got = menu_class.classify(combo | {"cooking_type": "국"}, record, KINDS)
    assert (got["course"], got["cooking_method"]) == ("main", "국·탕")
    steamed = combo | {"name": "소고기찜과 검은콩수제비", "cooking_type": "찜"}
    assert menu_class.classify(steamed, record, KINDS)["course"] == "side"


def test_one_protein_kind_split_over_rows_counts_together():
    """떡갈비찜: 돼지고기 50 + 쇠고기 30 (육류 80) outweigh 가래떡 60; vegetables never add up."""
    kinds = KINDS | {"pork": "육류", "rice_cake": "곡류·면·떡", "onion": "채소"}
    combo, record = _combo("떡갈비찜", "반찬", [("pork", 50), ("beef", 30), ("rice_cake", 60)])
    got = menu_class.classify(combo, record, kinds)
    assert (got["course"], got["main_ingredient_id"]) == ("main", "pork")
    combo, record = _combo("소고기채소볶음", "반찬", [("beef", 60), ("radish", 50), ("onion", 50)])
    assert menu_class.classify(combo, record, kinds)["main_ingredient_id"] == "beef"


def test_a_cooking_liquid_is_not_the_main_ingredient():
    """오렌지주스 200 g marinates 닭가슴살 150 g; it counts only when nothing else is weighed."""
    kinds = KINDS | {"juice": "과일"}
    combo, record = _combo("닭가슴살스테이크", "반찬", [("beef", 150), ("juice", 200)])
    combo["ingredients"][1]["name"] = "오렌지주스"
    assert menu_class.classify(combo, record, kinds)["course"] == "main"
    combo["ingredients"] = combo["ingredients"][1:]
    assert menu_class.classify(combo, record, kinds)["main_ingredient_id"] == "juice"


def test_keep_reads_only_the_dish_after_a_side_part():
    combo, record = _combo("매실장아찌와 과메기구이", "반찬", [("cod", 60)])
    got = menu_class.classify(combo, record, KINDS)
    assert (got["keep"], got["course"]) == (False, "main")
    combo, record = _combo("과메기를 곁들인 무장아찌", "반찬", [("cod", 60)])
    assert menu_class.classify(combo, record, KINDS)["keep"] is True


def test_unweighed_menu_uses_the_ai_main_ingredient():
    combo, record = _combo("코다리 양념구이", "반찬", [])
    combo["ingredients"] = [
        {"ingredient_id": "cod", "name": "코다리", "amount": {"unit": "적당량"}}
    ]
    got = menu_class.classify(combo, record | {"main_ingredient_id": "cod"}, KINDS)
    assert (got["course"], got["main_ingredient_basis"]) == ("main", "ai_estimate")


def test_a_counted_protein_row_defers_to_the_ai_main_ingredient():
    """대하 4마리 has no weight; spinach 50g must not win the comparison by default."""
    combo, record = _combo("대하조림", "반찬", [("radish", 50)])
    combo["ingredients"].append(
        {
            "ingredient_id": "cod",
            "name": "대하",
            "amount": {"unit": "마리", "fixed": {"min": 4, "max": 4}},
        }
    )
    got = menu_class.classify(combo, record | {"main_ingredient_id": "cod"}, KINDS)
    assert (got["course"], got["main_ingredient_basis"]) == ("main", "ai_estimate")


def test_shipped_menus_with_an_unweighed_protein_use_the_ai_pick():
    kinds = menu_class.ingredient_kinds()
    catalog = catalog_module.load_catalog(include_imported=True)
    for combo in (c for c in catalog.combos if c.get("menu_class")):
        facts = combo["menu_class"]
        unweighed = any(
            menu_class.KIND_GROUPS.get(kinds.get(r["ingredient_id"])) in menu_class.PROTEIN_GROUPS
            and not menu_class._weight(r)
            and r["ingredient_id"] not in facts["stock_only_ids"]
            for r in combo["ingredients"]
        )
        if unweighed:  # or the protein the dish is named after (삼치튀김)
            assert facts["main_ingredient_basis"] in ("ai_estimate", "name"), combo["combo_id"]


@pytest.mark.parametrize(
    ("menu_id", "main"),
    [
        ("F2969", "삼치"),  # 삼치튀김, 타르타르소스: not the heavier 계란
        ("F0259", "아귀"),  # 아귀나가사키조림: not 새우
        ("F0518", "소고기"),  # 삼색소고기만두: not 달걀
        ("F0448", "홍합"),  # 홍합죽: not 쌀
        ("M00452", "새우"),  # 새우죽: not 쌀
        ("F0255", "동태포"),  # 검은콩피시볼조림: a whole bean is not the dish
        ("F1067", "밥"),  # 양배추롤&참치두부쌈장: 참치·두부 are in the sauce
        ("F0018", "새송이버섯"),  # 버섯 두유 소스 볶음: 두유 is the sauce
        ("F0247", "다진 쇠고기"),  # 쇠고기표고찜: "다진" is the cut, not the 달걀
        ("F0798", "다진 쇠고기"),  # 쇠고기와 검은콩 요리: not the 토마토 side dish
    ],
)
def test_the_protein_a_dish_is_named_after_is_its_main_ingredient(menu_id, main):
    catalog = catalog_module.load_catalog(include_imported=True)
    combo = catalog.get(menu_id, catalog.latest_version(menu_id))
    row = next(
        r
        for r in combo["ingredients"]
        if r["ingredient_id"] == combo["menu_class"]["main_ingredient_id"]
    )
    assert row["name"] == main


def _check(check_kind, status="confirmed", **over):
    check = {
        "combo_id": "F9001",
        "version": 1,
        "content_sha256": "sha256:x",
        "kind": check_kind,
        "status": status,
        "evidence": [{"source": "레시피 원문", "text": "소갈비 300g"}],
        "reviewed_by": "R3",
        "cross_checked_by": "R5",
        "reviewed_on": "2026-12-10",
    }
    check.update(over)
    return {k: v for k, v in check.items() if v is not None}


@pytest.mark.parametrize(
    "kind, field, value",
    [
        ("one_bowl", "course", "main"),
        ("side_use", "course", "side"),
        ("not_dinner", "dinner", False),
    ],
)
def test_a_confirmed_check_overrides_the_rule(kind, field, value):
    combo, record = _combo("인삼갈비탕", "국&찌개", [("beef", 300), ("radish", 50)])
    facts = menu_class.classify(combo, record, KINDS)
    got = menu_class.apply_check(facts, _check(kind))
    assert got[field] == value and got["role_check"]["cross_checked_by"] == "R5"
    assert got["role_check"]["status"] == "confirmed"


@pytest.mark.parametrize("kind", ["one_bowl", "side_use"])
def test_a_candidate_course_check_changes_nothing(kind):
    draft = _check(kind, "candidate", reviewed_by=None, cross_checked_by=None, reviewed_on=None)
    assert menu_class.confirmed_checks([draft]) == {}


def test_a_candidate_not_dinner_holds_the_matching_menu(seed):
    combo = reviewed(seed.combos[:1])[0]
    record = _record(combo)
    key = (record["combo_id"], record["version"])
    draft = _check(
        "not_dinner",
        "candidate",
        combo_id=key[0],
        version=key[1],
        content_sha256=record["content_sha256"],
        evidence=[{"source": "레시피 원문", "text": "간식 전용"}],
        reviewed_by=None,
        cross_checked_by=None,
        reviewed_on=None,
    )
    attach_menu_classes([combo], [record], {key: record["content_sha256"]}, checks=[draft])
    assert combo["menu_class"]["dinner"] is False
    assert combo["menu_class"]["role_check"] == {
        "kind": "not_dinner",
        "evidence": draft["evidence"],
        "status": "candidate",
    }


def test_a_candidate_and_confirmed_check_cannot_share_a_menu_version():
    draft = _check(
        "side_use", "candidate", reviewed_by=None, cross_checked_by=None, reviewed_on=None
    )
    with pytest.raises(CatalogError, match="two checks"):
        menu_class.confirmed_checks([draft, _check("not_dinner")])


@pytest.mark.parametrize(
    "over, problem",
    [
        ({"status": "candidate"}, "reviewed_by"),
        ({"cross_checked_by": "R3"}, "cross_checked_by"),
        ({"cross_checked_by": "R1"}, "cross_checked_by"),
        ({"reviewed_on": "2999-01-01"}, "reviewed_on_future"),
        ({"kind": "main"}, "kind"),
        ({"evidence": [{"source": "x"}]}, "evidence"),
    ],
)
def test_a_malformed_check_stops_loading(over, problem):
    combo, _ = _combo("인삼갈비탕", "국&찌개", [("beef", 300)])
    with pytest.raises(CatalogError, match=problem):
        menu_class.confirmed_checks([_check("one_bowl", **over)])


def test_shipped_soups_are_sides_until_a_person_confirms():
    catalog = catalog_module.load_catalog(include_imported=True)
    for combo in (c for c in catalog.combos if c.get("menu_class")):
        facts = combo["menu_class"]
        kind = facts.get("role_check", {}).get("kind")
        if facts["role"] == "soup" and kind in (None, "not_dinner"):
            assert facts["course"] == "side", combo["combo_id"]
        assert facts["dinner"] is (kind != "not_dinner")


def test_every_shipped_menu_has_a_course_and_known_kinds():
    """No 미분류: every classified menu lands in a tab with a known main ingredient."""
    kinds = menu_class.ingredient_kinds()
    catalog = catalog_module.load_catalog(include_imported=True)
    classified = [c for c in catalog.combos if c.get("menu_class")]
    assert classified
    for combo in classified:
        facts = combo["menu_class"]
        assert facts["course"] in menu_class.COURSES, combo["combo_id"]
        assert facts["cooking_method"] in menu_class.COOK_METHODS
        assert facts["main_ingredient_basis"] != "none", combo["combo_id"]
        assert all(r["ingredient_id"] in kinds for r in combo["ingredients"]), combo["combo_id"]


def test_shipped_records_match_the_menus_they_read():
    """A stale record would be ignored silently: fail here instead."""
    records = json.loads(menu_class.MENU_CLASS.read_text("utf-8"))
    raw = json.loads(catalog_module.IMPORTED[0].read_text("utf-8"))
    raw += json.loads(catalog_module.IMPORTED_HOME[0].read_text("utf-8"))
    hashes = {(c["combo_id"], c["version"]): content_hash(c) for c in raw}
    for record in records:
        key = (record["combo_id"], record["version"])
        assert hashes.get(key) == record["content_sha256"], key
    catalog_module.load_catalog(include_imported=True)


def test_a_protein_kind_total_wins_a_tie_with_a_later_heavier_row():
    """육류 50 + 30 = 80 ties 가래떡 80 listed after: the earlier (protein) row wins."""
    kinds = KINDS | {"pork": "육류", "rice_cake": "곡류·면·떡"}
    combo, record = _combo("떡갈비찜", "반찬", [("pork", 50), ("beef", 30), ("rice_cake", 80)])
    got = menu_class.classify(combo, record, kinds)
    assert (got["course"], got["main_ingredient_id"]) == ("main", "pork")


def test_only_a_weighed_liquid_keeps_the_weight_basis():
    """주스 is the only weighed row: weight, not the AI pick; an unweighed 두유 asks nothing."""
    kinds = KINDS | {"juice": "과일", "soymilk": "두부·콩"}
    combo, record = _combo("감자냉채", "반찬", [("juice", 2)])
    combo["ingredients"][0]["name"] = "파인애플주스"
    combo["ingredients"].append(
        {"ingredient_id": "soymilk", "name": "두유", "amount": {"unit": "컵"}}
    )
    got = menu_class.classify(combo, record | {"main_ingredient_id": "radish"}, kinds)
    assert (got["main_ingredient_id"], got["main_ingredient_basis"]) == ("juice", "weight")


def test_every_shipped_liquid_name_is_listed():
    """A new 딸기우유·아몬드 밀크 must join LIQUIDS (or this list of solids) before it ships."""
    solids = {"사워크림", "크림치즈", "크림수프"}  # spooned or instant powder, not poured
    looks_liquid = re.compile(r"우유|두유|주스|쥬스|즙|크림|밀크")
    kinds = menu_class.ingredient_kinds()
    catalog = catalog_module.load_catalog(include_imported=True)
    missing = (
        {
            row["name"]
            for combo in catalog.combos
            if combo.get("menu_class")
            for row in combo["ingredients"]
            if looks_liquid.search(row["name"])
            and kinds.get(row["ingredient_id"]) not in menu_class.NOT_MAIN_KINDS
        }
        - menu_class.LIQUIDS
        - solids
    )
    assert not missing, f"add to menu_class.LIQUIDS or the solids here: {sorted(missing)}"


def test_a_whole_bean_salad_is_a_side_but_tofu_salad_stays_main():
    """완두콩·병아리콩 샐러드 goes beside a 주찬 (주덕초, KAIST menus); 두부 salad is rule 5."""
    kinds = KINDS | {"chickpea": "두부·콩", "tofu": "두부·콩", "tangerine": "과일"}
    combo, record = _combo("감귤콩샐러드", "반찬", [("chickpea", 28), ("tangerine", 20)])
    combo["ingredients"][0]["name"] = "병아리콩"
    assert menu_class.classify(combo, record, kinds)["course"] == "side"
    combo, record = _combo("두부채소샐러드", "반찬", [("tofu", 100), ("radish", 50)])
    combo["ingredients"][0]["name"] = "두부"
    assert menu_class.classify(combo, record, kinds)["course"] == "main"
    combo, record = _combo("서리태두부 샐러드", "반찬", [("tofu", 60), ("radish", 50)])
    combo["ingredients"][0]["name"] = "두부(서리태)"
    assert menu_class.classify(combo, record, kinds)["course"] == "main"
    combo, record = _combo("유부샐러드", "반찬", [("tofu", 60), ("radish", 50)])
    combo["ingredients"][0]["name"] = "유부"
    assert menu_class.classify(combo, record, kinds)["course"] == "main"
    combo, record = _combo("물파래콩전", "반찬", [("chickpea", 50)])
    combo["ingredients"][0]["name"] = "노란콩"
    assert menu_class.classify(combo, record, kinds)["course"] == "main"


def test_a_pickled_side_stays_a_side_even_when_named_after_a_protein():
    catalog = catalog_module.load_catalog(include_imported=True)
    combo = catalog.get("F2961", catalog.latest_version("F2961"))  # 유부초절임
    assert combo["menu_class"]["course"] == "side"
