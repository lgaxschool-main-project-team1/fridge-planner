import pytest
from conftest import base_conditions

from app.planning.menu_tools import R3MenuTools


def _all_names(tools, cond, **search):
    names, offset = [], 0
    while offset is not None:
        page = tools.challenge_vegetables(cond, offset=offset, limit=7, **search)
        assert page["status"] == "ok"
        names += [i["vegetable"] for i in page["items"]]
        offset = page["next_offset"]
    return names


def test_list_pages_are_stable_and_menu_vegetables_come_first(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None)
    first = tools.challenge_vegetables(cond, limit=7)
    names = _all_names(tools, cond)
    assert len(names) == len(set(names)) == first["total"] > 30
    # C001 is the only verified menu: its challenge options lead, with their menu IDs.
    assert first["items"][:2] == [
        {"ingredient_id": "carrot", "vegetable": "당근", "menu_ids": ["C001"]},
        {"ingredient_id": "broccoli", "vegetable": "브로콜리", "menu_ids": ["C001"]},
    ]
    assert all(i["menu_ids"] == [] for i in first["items"][2:])


@pytest.mark.parametrize(
    ("over", "gone"),
    [
        ({"allergies": ["토마토"]}, {"토마토", "방울토마토"}),
        ({"allergies": ["대두"]}, {"콩나물", "풋콩"}),
        ({"required_exclusions": ["가지"]}, {"가지"}),
    ],
)
def test_family_allergens_and_exclusions_never_appear(verified_catalog, over, gone):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None, **over)
    assert not gone & set(_all_names(tools, cond))
    search = tools.challenge_vegetables(cond, query=sorted(gone)[0])
    assert search["status"] in {"hidden", "ok"}
    assert not gone & {i["vegetable"] for i in search["items"]}
    assert sorted(gone)[0] in search["hidden"]
    for name in gone:
        assert tools.check_challenge_vegetable(cond, name)["status"] == "blocked"


def test_search_matches_part_of_a_name(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None)
    found = tools.challenge_vegetables(cond, query=" 버섯 ")
    assert found["status"] == "ok" and found["total"] >= 5
    assert all("버섯" in i["vegetable"] for i in found["items"])
    assert tools.challenge_vegetables(cond, query="두리안")["status"] == "not_found"
    # Seasonings and non-challenge rows are never listed.
    assert tools.challenge_vegetables(cond, query="참기름")["status"] == "not_found"


def test_tomato_only_search_is_hidden_with_a_reason(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None, allergies=["토마토"])
    result = tools.challenge_vegetables(cond, query="토마토")
    assert result == {
        "status": "hidden",
        "total": 0,
        "items": [],
        "next_offset": None,
        "hidden": ["노란 토마토", "대추방울토마토", "방울토마토", "토마토"],
    }


@pytest.mark.parametrize(
    ("over", "status"),
    [
        ({"allergy_status": "unknown"}, "allergy_unconfirmed"),
        ({"allergy_status": None}, "allergy_unconfirmed"),
        ({"allergies": ["알수없는것"]}, "allergy_unresolved"),
        ({"required_exclusions": ["알수없는것"]}, "allergy_unresolved"),
        ({"servings": {"adults": 2, "children": 0}}, "no_child"),
        ({"allergies": "대두"}, "conditions_invalid"),
    ],
)
def test_unsafe_conditions_list_nothing(verified_catalog, over, status):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None, **over)
    result = tools.challenge_vegetables(cond)
    assert result["status"] == status and result["items"] == []
    assert tools.check_challenge_vegetable(cond, "오이")["status"] == status


def test_save_check_accepts_only_listed_safe_vegetables(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None)
    assert tools.check_challenge_vegetable(cond, "오이") == {
        "status": "ok",
        "vegetable": "오이",
        "menu_ids": [],
    }
    assert tools.check_challenge_vegetable(cond, "브로콜리")["menu_ids"] == ["C001"]
    assert tools.check_challenge_vegetable(cond, "마늘")["status"] == "not_found"


@pytest.mark.parametrize(("offset", "limit"), [(-1, 10), (0, 0), (0, 51), ("0", 10)])
def test_bad_paging_is_a_caller_error(verified_catalog, offset, limit):
    with pytest.raises(ValueError):
        R3MenuTools(verified_catalog).challenge_vegetables(
            base_conditions(challenge=None), offset=offset, limit=limit
        )


def test_custom_vegetable_needs_the_parent_to_confirm_no_allergy(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None)
    asked = tools.check_custom_vegetable(cond, "  고 수 ")
    assert asked == {
        "status": "needs_confirmation",
        "vegetable": "고 수",
        "custom": False,
        "menu_ids": [],
    }
    added = tools.check_custom_vegetable(cond, "고수", parent_confirmed=True)
    assert added == {"status": "ok", "vegetable": "고수", "custom": True, "menu_ids": []}


@pytest.mark.parametrize(
    ("over", "name"),
    [
        ({"allergies": ["대두"]}, "검은콩잎"),  # "콩" is read as soybean
        ({"allergies": ["토마토"]}, "흑토마토"),
        ({"allergies": ["밀"]}, "밀싹"),
        ({"required_exclusions": ["오이"]}, "가시오이"),
    ],
)
def test_custom_name_mentioning_a_family_allergen_is_blocked(verified_catalog, over, name):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None, **over)
    result = tools.check_custom_vegetable(cond, name, parent_confirmed=True)
    assert result["status"] == "blocked" and result["custom"] is False


def test_custom_check_reuses_the_list_and_rejects_non_vegetables(verified_catalog):
    tools = R3MenuTools(verified_catalog)
    cond = base_conditions(challenge=None, allergies=["토마토"])
    assert tools.check_custom_vegetable(cond, "토마토")["status"] == "blocked"
    listed = tools.check_custom_vegetable(cond, "브로콜리")
    assert listed["status"] == "ok" and listed["custom"] is False
    assert tools.check_custom_vegetable(cond, "두부")["status"] == "not_vegetable"
    for bad in ("", "   ", None, "가지!", "가" * 21):
        assert tools.check_custom_vegetable(cond, bad)["status"] == "invalid_name"
    unknown = base_conditions(challenge=None, allergy_status="unknown")
    assert tools.check_custom_vegetable(unknown, "고수")["status"] == "allergy_unconfirmed"
