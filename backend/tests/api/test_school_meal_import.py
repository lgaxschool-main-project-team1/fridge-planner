from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import school_meals
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app
from app.db.households.meal_source import MealSource
from app.jobs.creation import IdempotencyConflict

HOUSEHOLD, OTHER, ACTOR, IMAGE, JOB, KEY = (str(uuid4()) for _ in range(6))
PATH = f"/v1/households/{HOUSEHOLD}/school-meals/imports"
BODY = {"source_type": "photo", "institution_name": "  우리  유치원 ", "image_id": IMAGE}
HEADERS = {"Idempotency-Key": KEY}


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(school_meals, "open_mysql", nullcontext)
    image_status = Mock(return_value=("meal_schedule", "stored"))
    create = Mock()
    publish = Mock()
    monkeypatch.setattr(school_meals, "read_image_status", image_status)
    monkeypatch.setattr(school_meals, "read_meal_source", lambda *_args, **_kwargs: (0, None))
    monkeypatch.setattr(school_meals, "create_job_once", create)
    monkeypatch.setattr(school_meals, "publish_job", publish)
    with TestClient(app) as client:
        yield client, image_status, create, publish


def test_initial_photo_is_validated_and_published(api):
    client, image_status, create, publish = api

    def persist(connection, **kwargs):
        kwargs["validate_new_job"](connection)
        assert kwargs["graph"] == "school_meal"
        assert kwargs["request_payload"] == {
            "source_type": "photo",
            "source_id": "photo:우리 유치원",
            "image_id": IMAGE,
        }
        return JOB, True

    create.side_effect = persist
    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 202
    assert response.json() == {"job_id": JOB, "status": "queued"}
    assert response.headers["Cache-Control"] == "no-store"
    assert str(image_status.call_args.kwargs["household_id"]) == HOUSEHOLD
    assert str(image_status.call_args.kwargs["image_id"]) == IMAGE
    assert image_status.call_args.kwargs["user_id"] == ACTOR
    publish.assert_called_once_with(JOB)


@pytest.mark.parametrize("status", [None, ("fridge", "stored"), ("meal_schedule", "deleted")])
def test_unavailable_photo_prevents_job_creation(api, status):
    client, image_status, create, publish = api
    image_status.return_value = status
    create.side_effect = lambda connection, **kwargs: kwargs["validate_new_job"](connection)

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "IMAGE_NOT_FOUND"
    publish.assert_not_called()


def test_replay_skips_photo_validation_and_dispatch(api):
    client, image_status, create, publish = api
    create.return_value = JOB, False

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 202 and response.json()["job_id"] == JOB
    image_status.assert_not_called()
    publish.assert_not_called()


@pytest.mark.parametrize(
    ("source_id", "expected"),
    [("photo:우리 유치원", 202), ("photo:다른 유치원", 409), ("neis:B10:1234567", 409)],
)
def test_new_import_requires_the_configured_source(api, monkeypatch, source_id, expected):
    client, _, create, publish = api
    selected = MealSource("kindergarten", "설정한 기관", source_id)
    monkeypatch.setattr(school_meals, "read_meal_source", lambda *_args, **_kwargs: (1, selected))

    def persist(connection, **kwargs):
        kwargs["validate_new_job"](connection)
        return JOB, True

    create.side_effect = persist
    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == expected
    if expected == 202:
        publish.assert_called_once_with(JOB)
    else:
        assert response.json()["error"]["code"] == "MEAL_SOURCE_MISMATCH"
        publish.assert_not_called()


def test_same_key_with_different_payload_returns_conflict(api):
    client, _, create, publish = api
    create.side_effect = IdempotencyConflict

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    publish.assert_not_called()


@pytest.mark.parametrize(
    ("user", "status"),
    [
        (None, 401),
        (AuthenticatedUser(ACTOR, frozenset({OTHER})), 404),
        (AuthenticatedUser(ACTOR, frozenset({HOUSEHOLD})), 403),
    ],
)
def test_only_an_active_parent_can_start_an_import(api, monkeypatch, user, status):
    client, image_status, create, publish = api
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    image_status.assert_not_called()
    create.assert_not_called()
    publish.assert_not_called()


def test_start_requires_idempotency_key(api):
    client, _, create, publish = api
    response = client.post(PATH, json=BODY)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"
    create.assert_not_called()
    publish.assert_not_called()
