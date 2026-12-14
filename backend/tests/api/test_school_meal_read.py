from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymysql.err import OperationalError

from app.api import school_meals
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.db.households.meal_source import MealSource, MealSourceProfileInvalid

HOME = str(uuid4())
CHILD = str(uuid4())
PATH = f"/v1/households/{HOME}/school-meals"
RANGE = {"child_id": CHILD, "start": "2026-12-01", "end": "2026-12-31"}
SOURCE = MealSource("daycare", "우리 어린이집", "photo:우리 어린이집")


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser("member", frozenset({HOME}))
    source = Mock(return_value=(1, SOURCE))
    reader = Mock(return_value=[])
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(school_meals, "open_mysql", nullcontext)
    monkeypatch.setattr(school_meals, "read_child_meal_source", source)
    monkeypatch.setattr(school_meals, "require_meal_source_child", Mock())
    monkeypatch.setattr(school_meals, "read_confirmed_school_meals", reader)
    with TestClient(app) as client:
        yield client, source, reader


@pytest.mark.parametrize("meal", [None, "pm_snack"])
def test_list_reads_selected_source_and_preserves_unknown_numbers(api, meal):
    client, source, reader = api
    reader.return_value = [
        {
            "source_id": SOURCE.source_id,
            "date": RANGE["start"],
            "meal": meal or "lunch",
            "confirmed": True,
            "confirmed_empty": False,
            "items": [{"menu": "현미밥", "allergy_numbers": None}],
        }
    ]
    params = {**RANGE, "meal": meal} if meal else RANGE

    response = client.get(PATH, params=params)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "child_id": CHILD,
        "source_id": SOURCE.source_id,
        "items": reader.return_value,
    }
    assert source.call_args.kwargs == {"household_id": HOME, "child_id": CHILD}
    reader.assert_called_once_with(
        None,
        household_id=HOME,
        source_id=SOURCE.source_id,
        start=date(2026, 12, 1),
        end=date(2026, 12, 31),
        meal=meal,
    )


def test_list_returns_empty_for_unconfigured_household(api):
    client, source, reader = api
    source.return_value = (0, None)

    response = client.get(PATH, params=RANGE)

    assert response.status_code == 200
    assert response.json() == {"child_id": CHILD, "source_id": None, "items": []}
    reader.assert_not_called()


def test_each_child_reads_its_own_source(api, monkeypatch):
    from app.db.households.meal_source import MealSourceChildNotFound

    client, source, reader = api
    sibling = str(uuid4())
    school = MealSource("elementary_school", "서울초등학교", "neis:B10:1234567")
    source.side_effect = lambda _c, *, household_id, child_id: (
        (1, school) if child_id == sibling else (1, SOURCE)
    )

    response = client.get(PATH, params={**RANGE, "child_id": sibling})

    assert response.status_code == 200
    assert response.json()["source_id"] == school.source_id
    assert reader.call_args.kwargs["source_id"] == school.source_id

    monkeypatch.setattr(
        school_meals, "require_meal_source_child", Mock(side_effect=MealSourceChildNotFound)
    )
    response = client.get(PATH, params=RANGE)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHILD_NOT_FOUND"


@pytest.mark.parametrize(
    ("user", "status"),
    [(None, 401), (AuthenticatedUser("outsider", frozenset()), 404)],
)
def test_list_checks_household_access_before_reading(api, monkeypatch, user, status):
    client, source, reader = api
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)

    response = client.get(PATH, params=RANGE)

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    source.assert_not_called()
    reader.assert_not_called()


@pytest.mark.parametrize(
    "invalid",
    [
        {"start": "2026-02-30"},
        {"end": "2026-11-30"},
        {"end": "2027-12-02"},
        {"meal": "breakfast"},
        {"source_id": "photo:other"},
        {"child_id": "not-a-uuid"},
    ],
)
def test_list_rejects_invalid_query(api, invalid):
    client, source, reader = api
    assert client.get(PATH, params={**RANGE, **invalid}).status_code == 422
    source.assert_not_called()
    reader.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (OperationalError(2013, "lost connection"), 503, "SCHOOL_MEAL_STORE_UNAVAILABLE"),
        (ValueError("invalid stored JSON"), 500, "SCHOOL_MEAL_DATA_INVALID"),
    ],
)
def test_list_guards_store_failures(api, error, status, code):
    client, _, reader = api
    reader.side_effect = error

    response = client.get(PATH, params=RANGE)

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == code


def test_invalid_profile_returns_domain_error_before_reading_meals(api, monkeypatch):
    client, source, reader = api
    monkeypatch.setattr(
        school_meals, "require_meal_source_child", Mock(side_effect=MealSourceProfileInvalid)
    )

    response = client.get(PATH, params=RANGE)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "MEAL_SOURCE_PROFILE_INVALID"
    assert response.headers["Cache-Control"] == "no-store"
    source.assert_not_called()
    reader.assert_not_called()
