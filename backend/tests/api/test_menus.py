from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api import menus
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership
from app.db.households.menu_confirmations import StoredMenuConfirmation
from app.db.households.profiles import ProfileNotFound
from app.planning import catalog

BATCH01_REVIEWS = Path(__file__).parent / "fixtures" / "ai_review_batch01.json"


@pytest.fixture
def menu_api(monkeypatch):
    household_id, account_id = str(uuid4()), str(uuid4())
    user = AuthenticatedUser(
        account_id,
        frozenset({household_id}),
        (HouseholdMembership(household_id, "parent"),),
    )
    conditions = {"allergy_status": "known", "allergies": ["땅콩"]}  # so labels are read
    load_conditions = Mock(return_value=conditions)
    # Pin the reviewed list to the 8 batch-01 records so the API checks do not move
    # with each AI review batch (batch-02 reviews hundreds more, #254).
    monkeypatch.setattr(catalog, "AI_REVIEWS", BATCH01_REVIEWS)
    menus._list_tools.cache_clear()  # built per process; rebuild from the pinned records
    monkeypatch.setattr(menus, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(
        menus, "read_profile_menu_snapshot", lambda *a, **kw: (4, load_conditions(*a, **kw))
    )
    monkeypatch.setattr(menus, "read_menu_confirmations", Mock(return_value={}))
    monkeypatch.setattr(menus, "read_favorite_menus", Mock(return_value=(0, [])))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    with TestClient(app) as client:
        yield client, household_id, load_conditions
    menus._list_tools.cache_clear()


def test_menu_endpoint_uses_the_reviewed_list_and_filters_before_paging(menu_api):
    client, household_id, load_conditions = menu_api
    path = f"/v1/households/{household_id}/menus"
    first = client.get(path, params={"food_group": "단백질", "limit": 2})
    assert first.status_code == 200
    assert first.headers["Cache-Control"] == "no-store"
    assert first.json()["total"] == 5
    assert first.json()["next_offset"] == 2
    second = client.get(path, params={"food_group": "단백질", "offset": 2, "limit": 50})
    pages = first.json()["items"] + second.json()["items"]
    assert len({item["menu_id"] for item in pages}) == 5
    assert all(item["main_food_group"] == "단백질" for item in pages)
    assert second.json()["next_offset"] is None

    all_menus = client.get(path).json()
    assert all_menus["status"] == "ok"
    assert all_menus["catalog_scope"] == "reviewed"
    assert all_menus["total"] == 8
    assert all(item["menu_id"].startswith("F") for item in all_menus["items"])
    searched = client.get(path, params={"q": "  수제비  "}).json()
    assert [item["menu_id"] for item in searched["items"]] == ["F2977"]
    assert client.get(path, params={"q": "수제비", "food_group": "단백질"}).json() == {
        "status": "not_found",
        "total": 0,
        "next_offset": None,
        "catalog_scope": "reviewed",
        "items": [],
    }
    load_conditions.assert_called_with(load_conditions.call_args.args[0], household_id=household_id)


def test_menu_endpoint_respects_known_missing_and_noncatalog_allergy_evidence(menu_api):
    client, household_id, load_conditions = menu_api
    path = f"/v1/households/{household_id}/menus"
    load_conditions.return_value = {"allergy_status": "known", "allergies": ["밀"]}
    items = {item["menu_id"]: item for item in client.get(path).json()["items"]}
    assert "F2977" not in items
    assert "label_unconfirmed" in items["F3065"]["needs_confirmation"]

    load_conditions.return_value = {"allergy_status": "unknown", "allergies": []}
    unknown = client.get(path).json()["items"]
    assert unknown
    assert all(
        {"allergy_unknown", "allergy_status_unknown"} & set(item["needs_confirmation"])
        for item in unknown
    )

    load_conditions.return_value = {
        "allergy_status": "known",
        "allergies": [],
        "required_exclusions": ["onion"],
    }
    reviewed = client.get(path).json()
    assert reviewed["catalog_scope"] == "reviewed"
    assert reviewed["items"]
    assert reviewed["total"] < 8
    load_conditions.return_value["required_exclusions"] = ["미등록재료"]
    assert client.get(path).json()["status"] == "allergy_unresolved"


def test_requires_parent_and_rejects_invalid_queries_before_loading_profile(menu_api, monkeypatch):
    client, household_id, load_conditions = menu_api
    path = f"/v1/households/{household_id}/menus"
    assert client.get(path, params={"food_group": "other"}).status_code == 422
    assert client.get(path, params={"limit": 51}).status_code == 422
    assert client.get(path, params={"section": "confirmed"}).status_code == 422
    assert client.get(f"/v1/households/{uuid4()}/menus").status_code == 404

    member = AuthenticatedUser(
        str(uuid4()), frozenset({household_id}), (HouseholdMembership(household_id, "member"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: member)
    assert client.get(path).status_code == 403
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: None)
    assert client.get(path).status_code == 401
    load_conditions.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ProfileNotFound(), 404, "HOUSEHOLD_NOT_FOUND"),
        (OperationalError(2013, "test"), 503, "MENU_LIST_STORE_UNAVAILABLE"),
    ],
)
def test_menu_endpoint_handles_database_failures(menu_api, error, status, code):
    client, household_id, load_conditions = menu_api
    load_conditions.side_effect = error
    response = client.get(f"/v1/households/{household_id}/menus")
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == code


def test_detail_shows_recipe_and_keeps_unverified_product_checks_blocked(menu_api):
    client, household_id, _ = menu_api
    path = f"/v1/households/{household_id}/menus/F3065"
    detail = client.get(path, params={"version": 1})
    assert detail.status_code == 200
    assert detail.headers["Cache-Control"] == "no-store"
    data = detail.json()
    assert data["profile_version"] == 4
    assert data["ingredients"]
    assert data["can_confirm"] is False
    assert data["product_checks"]
    checked_ids = {item["ingredient_id"] for item in data["product_checks"]}
    checked = [item for item in data["ingredients"] if item["ingredient_id"] in checked_ids]
    assert any(item["name"] == "국간장" for item in checked)
    assert all(item["allergen_ingredients"] is None for item in checked)
    assert all(
        item["product_id"] is None
        and item["label_hash"] is None
        and item["allowed"] == ["exclude", "unresolved"]
        for item in data["product_checks"]
    )
    assert data["confirmation"]["status"] == "not_confirmed"
    assert client.get(path, params={"version": 2}).status_code == 409
    assert client.get(path).json() == data
    assert client.get(path.replace("F3065", "C001"), params={"version": 1}).status_code == 404


def test_confirmation_rejects_label_missing_and_unknown_without_a_saved_result(
    menu_api, monkeypatch
):
    client, household_id, _ = menu_api

    def validate_before_save(*args, **kwargs):
        kwargs["validate"]({"allergy_status": "known", "allergies": ["땅콩"]})
        pytest.fail("A menu with unresolved product checks must not be saved")

    monkeypatch.setattr(menus, "save_menu_confirmation", validate_before_save)
    payload = {
        "menu_version": 1,
        "expected_profile_version": 4,
        "expected_version": 0,
        "product_answers": [],
    }
    path = f"/v1/households/{household_id}/menus/F3065/confirmation"
    missing_key = client.put(path, json=payload)
    assert missing_key.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"
    headers = {"Idempotency-Key": str(uuid4())}
    blocked = client.put(path, json=payload, headers=headers)
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "MENU_CONFIRMATION_UNRESOLVED"


def test_visible_list_reconfirmation_uses_current_profile_version_and_blockers(
    menu_api, monkeypatch
):
    client, household_id, _ = menu_api
    monkeypatch.setattr(
        menus,
        "read_menu_confirmations",
        Mock(return_value={"F3065": StoredMenuConfirmation(1, 3, 7)}),
    )
    result = client.get(f"/v1/households/{household_id}/menus")
    assert result.status_code == 200
    item = next(item for item in result.json()["items"] if item["menu_id"] == "F3065")
    assert item["confirmation"] == {
        "status": "reconfirm_required",
        "version": 7,
        "confirmed_menu_version": 1,
    }


def test_saved_favorites_sort_and_filter_before_paging(menu_api, monkeypatch):
    client, household_id, _ = menu_api
    path = f"/v1/households/{household_id}/menus"
    monkeypatch.setattr(menus, "read_favorite_menus", Mock(return_value=(2, ["F0673", "F3227"])))
    favorite = client.get(path, params={"limit": 1}).json()["items"][0]
    assert favorite["favorite"] is True and favorite["menu_id"] in {"F0673", "F3227"}
    page = client.get(path, params={"favorite_only": True, "offset": 1, "limit": 1}).json()
    assert page["total"] == 2 and page["next_offset"] is None
    assert page["items"][0]["menu_id"] != favorite["menu_id"]
    by_name = client.get(path, params={"sort": "name", "limit": 1}).json()["items"][0]
    assert by_name["menu_id"] == "F3065" and by_name["favorite"] is False
    detail = client.get(f"{path}/F0673", params={"version": 1}).json()
    assert detail["favorite"] is True


def test_search_category_reaches_the_reviewed_list(menu_api):
    client, household_id, _ = menu_api
    path = f"/v1/households/{household_id}/menus"
    items = client.get(path).json()["items"]
    for category in ("one_dish", "main", "soup", "side"):
        roles = {"side", "kimchi"} if category == "side" else {category}
        result = client.get(path, params={"category": category})
        assert result.status_code == 200
        assert result.json()["items"] == [item for item in items if item["role"] in roles]
    assert client.get(path, params={"category": "dessert"}).status_code == 422


def test_child_split_query_and_fields_reach_the_api(menu_api):
    # #315 review (R6): the field is required, so a Tool item without it would be a 500.
    client, household_id, _ = menu_api
    path = f"/v1/households/{household_id}/menus"
    items = client.get(path).json()["items"]
    assert items and all(item["child_split"] in ("together", "split", "pending") for item in items)
    for status in ("together", "split", "pending"):
        body = client.get(path, params={"child_split": status}).json()
        assert all(item["child_split"] == status for item in body["items"])
        assert body["total"] == sum(item["child_split"] == status for item in items)
    assert client.get(path, params={"child_split": "mild"}).status_code == 422
    detail = client.get(f"{path}/F3065", params={"version": 1}).json()
    assert detail["child_split"] in ("together", "split", "pending")


def test_reviewed_menu_detail_includes_versioned_recipe_steps(menu_api):
    client, household_id, _ = menu_api
    path = f"/v1/households/{household_id}/menus"
    menu = client.get(path).json()["items"][0]
    result = client.get(f"{path}/{menu['menu_id']}", params={"version": menu["version"]})

    assert result.status_code == 200
    detail = result.json()
    assert set(detail["steps"]) == {"common", "adult", "child", "split", "guide"}
    steps = detail["steps"]["common"] + detail["steps"]["adult"] + detail["steps"]["child"]
    assert steps
    assert all(set(step) == {"no", "text"} and step["text"] for step in steps)
    guide = detail["steps"]["guide"]
    assert [s["no"] for s in guide["steps"]["common"]] == [
        s["no"] for s in detail["steps"]["common"]
    ]
    assert guide["before_start"] and guide["sources"]
    assert detail["cooking_confirmed"] == menu["cooking_confirmed"]
