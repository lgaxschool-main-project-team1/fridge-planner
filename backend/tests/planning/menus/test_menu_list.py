"""Menu list Tool: pre-confirmation list (후보군), favorite chips and search (기획서 30·32쪽)."""

import copy

import pytest
from conftest import base_conditions, make_catalog

from app.planning.catalog import DATA_REVIEW_CHECKLIST
from app.planning.menu_tools import R3MenuTools

REVIEW = {
    "method": "ai_dual_review",
    "requested_by": "R3",
    "reviewed_on": "2026-12-04",
    "passes": [
        {"direction": d, "model": "model", "checklist": {k: True for k in DATA_REVIEW_CHECKLIST}}
        for d in ("source_to_converted", "converted_to_source")
    ],
    "invariants_ok": True,
}


def reviewed(combos):
    return [{**copy.deepcopy(c), "data_review": copy.deepcopy(REVIEW)} for c in combos]


def cond(**over):
    return base_conditions(challenge=None, **over)


@pytest.fixture
def tools(tmp_path, seed):
    return R3MenuTools(make_catalog(tmp_path, reviewed(seed.combos)))


def ids(result):
    return [item["menu_id"] for item in result["items"]]


def test_lists_only_team_reviewed_menus(tmp_path, seed):
    # #254 option 1: recipes are reviewed before the Tool (replaces the 2026-12-03 decision).
    combos = reviewed(seed.combos[:3]) + [copy.deepcopy(c) for c in seed.combos[3:]]
    result = R3MenuTools(make_catalog(tmp_path, combos)).menu_list(cond(), limit=50)
    assert {*ids(result)} == {c["combo_id"] for c in seed.combos[:3]}


def test_no_reviewed_menu_is_no_menu(seed):
    assert R3MenuTools(seed).menu_list(cond())["status"] == "no_menu"


def test_lists_every_reviewed_menu(tools):
    result = tools.menu_list(cond(), limit=50)
    assert result["status"] == "ok" and result["total"] == 10
    item = result["items"][0]
    assert set(item) >= {"menu_id", "version", "name", "cooking_confirmed", "time_measured"}
    assert item["cooking_confirmed"] is False and item["time_measured"] is False


def test_family_allergen_removes_menus(tools):
    result = tools.menu_list(cond(allergies=["돼지고기"]), limit=50)
    assert "C002" not in ids(result) and "C006" not in ids(result)
    assert result["total"] == 8


def test_every_menu_excluded_says_so(tools):
    assert tools.menu_list(cond(allergies=["대두", "돼지고기"]))["status"] == "excluded"


def test_school_lunch_of_one_day_does_not_shrink_the_list(tools):
    lunch = {"status": "ok", "items": [{"main_category": "닭고기", "cooking_type": "볶음"}]}
    assert "C001" in ids(tools.menu_list(cond(school_meal=lunch), limit=50))


def test_unknown_allergy_is_listed_with_its_confirmation(tools):
    # Parents who answered 모름 must still be able to look; A8 asks before approval.
    result = tools.menu_list(cond(allergy_status="unknown"), limit=50)
    assert result["status"] == "ok"
    unknown = {"allergy_unknown", "allergy_status_unknown"}
    assert all(unknown & set(item["needs_confirmation"]) for item in result["items"])


@pytest.mark.parametrize(
    ("over", "status"),
    [
        ({"allergy_status": None}, "allergy_status_missing"),
        ({"allergies": ["없는알레르기"]}, "allergy_unresolved"),
        ({"servings": "two"}, "conditions_invalid"),
    ],
)
def test_conditions_that_block_the_whole_list(tools, over, status):
    assert tools.menu_list(cond(**over))["status"] == status


def test_retired_latest_version_hides_the_menu(tmp_path, seed):
    c001 = seed.combos[0]
    retired = {**copy.deepcopy(c001), "version": 2, "status": "retired"}
    catalog = make_catalog(tmp_path, reviewed([c001, retired]))
    assert R3MenuTools(catalog).menu_list(cond())["status"] == "no_menu"


def test_search_and_paging(tools):
    assert ids(tools.menu_list(cond(), query=" 국수 ")) == ["C007"]
    assert tools.menu_list(cond(), query="피자")["status"] == "not_found"
    # #417: spaces and 계란/쇠고기 spellings are ignored; ingredient names match too.
    assert ids(tools.menu_list(cond(), query="소고기무국")) == ["C003"]
    assert ids(tools.menu_list(cond(), query="쇠고기 무국")) == ["C003"]
    assert ids(tools.menu_list(cond(), query="오징어")) == ["C008"]
    assert set(ids(tools.menu_list(cond(), query="계란"))) == {"C007", "C010"}
    assert set(ids(tools.menu_list(cond(), query="양배추"))) == {"C008"}
    # Name matches come before ingredient-only ones, even a favorite (C006 카레라이스).
    pork = tools.menu_list(cond(), query="돼지고기", favorite_menu_ids=["C006"])
    assert ids(pork) == ["C002", "C006"]
    # Seasonings are in almost every menu, so they match by menu name only.
    assert tools.menu_list(cond(), query="진간장")["status"] == "not_found"
    first = tools.menu_list(cond(), limit=4)
    assert first["next_offset"] == 4 and len(first["items"]) == 4
    last = tools.menu_list(cond(), offset=8, limit=4)
    assert last["next_offset"] is None and len(last["items"]) == 2


@pytest.mark.parametrize(("offset", "limit"), [(True, 20), (0, False), (-1, 20), (0, 0), (0, 51)])
def test_bad_paging_is_rejected(tools, offset, limit):
    with pytest.raises(ValueError):
        tools.menu_list(cond(), offset=offset, limit=limit)


def test_favorites_come_first(tools):
    assert ids(tools.menu_list(cond(), favorite_menu_ids=["C009", "C004"]))[:2] == ["C004", "C009"]
    item = tools.menu_list(cond(), query="두부조림", favorite_menu_ids=["C004"])["items"][0]
    assert item["favorite"] is True


def test_list_matches_the_recommendation_filter(tmp_path, verified_catalog):
    # A parent must never confirm a menu the recommendation filter would drop, or miss one it keeps.
    tools = R3MenuTools(make_catalog(tmp_path, reviewed(verified_catalog.combos)))
    for conditions in (cond(), cond(allergies=["닭고기"]), cond(allergy_status="unknown")):
        listed = {i["menu_id"] for i in tools.menu_list(conditions, limit=50)["items"]}
        ranked = {c["menu_id"] for c in tools.rank_menus(conditions)["candidates"]}
        assert ranked == (listed & {"C001"})


def test_a_held_menu_is_not_ranked(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    assert [c["menu_id"] for c in tools.rank_menus(cond())["candidates"]] == ["C001"]

    verified_catalog.combos[0]["menu_class"] = {"dinner": False}
    result = tools.rank_menus(cond())
    assert result["candidates"] == [] and result["exhausted"] is False


def test_a_held_menu_is_still_searchable(tools):
    combo = tools.catalog.combos[0]
    combo["menu_class"] = {"dinner": False}
    assert "C001" in ids(tools.menu_list(cond(), query=combo["name"]))


def test_listing_alone_does_not_open_recommendations(tools):
    assert tools.menu_list(cond())["status"] == "ok"
    assert tools.rank_menus(cond())["candidates"] == []
