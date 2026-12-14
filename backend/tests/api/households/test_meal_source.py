import json
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.households import meal_source
from app.api.main import app
from app.db.households.meal_source import (
    MealSource,
    MealSourceChildNotFound,
    MealSourceProfileInvalid,
    MealSourceVersionConflict,
    read_child_meal_sources,
)
from app.tools import neis_schools
from app.tools.neis_schools import SchoolDirectoryUnavailable

HOUSEHOLD = str(uuid4())
ACTOR = str(uuid4())
CHILD = str(uuid4())
SIBLING = str(uuid4())
LIST_PATH = f"/v1/households/{HOUSEHOLD}/meal-sources"
PATH = f"{LIST_PATH}/{CHILD}"
BODY = {"expected_version": 0, "kind": "daycare", "institution_name": "  우리  어린이집 "}


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(meal_source, "open_mysql", nullcontext)
    monkeypatch.setattr(meal_source, "get_school_name", lambda _: "공식 초등학교")
    monkeypatch.setattr(meal_source, "require_meal_source_child", Mock())
    read = Mock(return_value=(0, None))
    update = Mock(side_effect=lambda _connection, **kwargs: (1, kwargs["source"]))
    monkeypatch.setattr(meal_source, "read_child_meal_source", read)
    monkeypatch.setattr(meal_source, "update_child_meal_source", update)
    with TestClient(app) as client:
        yield client, read, update


def test_list_has_each_child_with_its_own_source(api, monkeypatch):
    client, _, _ = api
    daycare = MealSource("daycare", "우리 어린이집", "photo:우리 어린이집")
    read_all = Mock(return_value=[(CHILD, 0, None), (SIBLING, 2, daycare)])
    monkeypatch.setattr(meal_source, "read_child_meal_sources", read_all)

    response = client.get(LIST_PATH)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "household_id": HOUSEHOLD,
        "items": [
            {"child_id": CHILD, "version": 0, "source": None},
            {
                "child_id": SIBLING,
                "version": 2,
                "source": {
                    "kind": "daycare",
                    "institution_name": "우리 어린이집",
                    "source_id": "photo:우리 어린이집",
                },
            },
        ],
    }
    assert read_all.call_args.kwargs["household_id"] == HOUSEHOLD


def test_update_targets_the_child_in_the_path(api):
    client, _, update = api
    response = client.put(PATH, json=BODY)

    assert response.status_code == 200
    assert response.json()["child_id"] == CHILD
    assert response.json()["household_id"] == HOUSEHOLD
    assert update.call_args.kwargs["child_id"] == CHILD
    assert update.call_args.kwargs["household_id"] == HOUSEHOLD


def test_unknown_child_returns_404(api, monkeypatch):
    client, _, update = api
    update.side_effect = MealSourceChildNotFound
    response = client.put(PATH, json=BODY)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHILD_NOT_FOUND"

    # Elementary schools check the child before calling NEIS.
    lookup = Mock(return_value="공식 초등학교")
    monkeypatch.setattr(meal_source, "get_school_name", lookup)
    monkeypatch.setattr(
        meal_source, "require_meal_source_child", Mock(side_effect=MealSourceChildNotFound)
    )
    body = {"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"}
    response = client.put(PATH, json=body)
    assert response.status_code == 404
    lookup.assert_not_called()


@pytest.mark.parametrize(
    ("overrides", "source_id"),
    [
        ({}, "photo:우리 어린이집"),
        ({"kind": "kindergarten"}, "photo:우리 어린이집"),
        ({"kind": "elementary_school", "school_id": "neis:B10:1234567"}, "neis:B10:1234567"),
    ],
)
def test_update_returns_the_canonical_source(api, overrides, source_id):
    client, _, update = api
    response = client.put(PATH, json={**BODY, **overrides})

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["version"] == 1
    name = "공식 초등학교" if "school_id" in overrides else "우리 어린이집"
    assert response.json()["source"]["institution_name"] == name
    assert response.json()["source"]["source_id"] == source_id
    assert update.call_args.kwargs["expected_version"] == 0
    assert update.call_args.kwargs["user_id"] == ACTOR


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "elementary_school"},
        {"kind": "elementary_school", "school_id": "untrusted"},
        {"school_id": "neis:B10:1234567"},
        {"expected_version": True},
        {"institution_name": "  "},
    ],
)
def test_invalid_selection_returns_422(api, overrides):
    client, _, update = api
    assert client.put(PATH, json={**BODY, **overrides}).status_code == 422
    update.assert_not_called()


def test_stale_version_requires_refresh(api):
    client, _, update = api
    update.side_effect = MealSourceVersionConflict
    response = client.put(PATH, json=BODY)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VERSION_CONFLICT"


@pytest.mark.parametrize(
    ("user", "status"),
    [
        (None, 401),
        (AuthenticatedUser(ACTOR, frozenset({str(uuid4())})), 404),
        (AuthenticatedUser(ACTOR, frozenset({HOUSEHOLD})), 403),
    ],
)
def test_source_setting_is_parent_only(api, monkeypatch, user, status):
    client, read, update = api
    read_all = Mock()
    monkeypatch.setattr(meal_source, "read_child_meal_sources", read_all)
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    assert client.get(LIST_PATH).status_code == status
    assert client.put(PATH, json=BODY).status_code == status
    read_all.assert_not_called()
    read.assert_not_called()
    update.assert_not_called()


def test_elementary_selection_needs_only_school_id(api, monkeypatch):
    client, _, update = api
    lookup = Mock(return_value=None)
    monkeypatch.setattr(meal_source, "get_school_name", lookup)
    body = {"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"}
    assert client.put(PATH, json=body).status_code == 404
    update.assert_not_called()
    lookup.return_value = "공식 초등학교"
    response = client.put(PATH, json=body)
    assert response.status_code == 200
    assert response.json()["source"]["institution_name"] == "공식 초등학교"


def test_stale_elementary_selection_skips_neis(api, monkeypatch):
    client, read, update = api
    read.return_value = (1, None)
    lookup = Mock(side_effect=SchoolDirectoryUnavailable)
    monkeypatch.setattr(meal_source, "get_school_name", lookup)

    response = client.put(
        PATH,
        json={"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VERSION_CONFLICT"
    lookup.assert_not_called()
    update.assert_not_called()


def test_elementary_selection_rechecks_version_after_neis(api):
    client, _, update = api
    update.side_effect = MealSourceVersionConflict

    response = client.put(
        PATH,
        json={"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"},
    )

    assert response.status_code == 409
    update.assert_called_once()


def test_elementary_selection_returns_503_for_malformed_school_metadata(api, monkeypatch):
    client, _, update = api
    monkeypatch.setenv("ONEEAT_NEIS_API_KEY", "test-only")
    monkeypatch.setattr(meal_source, "get_school_name", neis_schools.get_school_name)
    monkeypatch.setattr(
        neis_schools,
        "fetch_neis_json",
        Mock(return_value={"schoolInfo": [{"head": []}, {"row": []}]}),
    )

    response = client.put(
        PATH,
        json={"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SCHOOL_DIRECTORY_UNAVAILABLE"
    update.assert_not_called()


@pytest.mark.parametrize(
    ("method", "path", "body", "reader"),
    [
        ("PUT", PATH, BODY, "update_child_meal_source"),
        (
            "PUT",
            PATH,
            {"expected_version": 0, "kind": "elementary_school", "school_id": "neis:B10:1234567"},
            "require_meal_source_child",
        ),
    ],
)
def test_invalid_profile_has_distinct_error_and_skips_neis(
    api, monkeypatch, method, path, body, reader
):
    client, _, _ = api
    monkeypatch.setattr(meal_source, reader, Mock(side_effect=MealSourceProfileInvalid))
    school_lookup = Mock()
    monkeypatch.setattr(meal_source, "get_school_name", school_lookup)

    response = client.request(method, path, json=body)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "MEAL_SOURCE_PROFILE_INVALID"
    assert response.headers["Cache-Control"] == "no-store"
    school_lookup.assert_not_called()


def test_list_with_invalid_stored_child_id_returns_profile_error(api, monkeypatch):
    client, _, _ = api
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (
        json.dumps({"members": [{"kind": "child", "member_id": None}]}),
    )
    monkeypatch.setattr(meal_source, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(meal_source, "read_child_meal_sources", read_child_meal_sources)

    response = client.get(LIST_PATH)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "MEAL_SOURCE_PROFILE_INVALID"
    assert response.headers["Cache-Control"] == "no-store"
