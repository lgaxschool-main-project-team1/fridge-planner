import json
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import school_meals
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app
from app.db.households.meal_source import MealSource, require_meal_source_child
from app.jobs import creation
from app.jobs.creation import IdempotencyConflict

HOUSEHOLD, OTHER, ACTOR, IMAGE, JOB, KEY, CHILD = (str(uuid4()) for _ in range(7))
PATH = f"/v1/households/{HOUSEHOLD}/school-meals/imports"
BODY = {
    "source_type": "photo",
    "child_id": CHILD,
    "institution_name": "  우리  유치원 ",
    "image_id": IMAGE,
}
HEADERS = {"Idempotency-Key": KEY}
ELEMENTARY_SOURCE = MealSource("elementary_school", "우리 초등학교", "neis:B10:1234567")
NEIS_BODY = {"source_type": "neis", "child_id": CHILD, "start": "2026-12-01", "end": "2026-12-31"}
NEIS_JOB = {"source_type": "neis", "start": "2026-12-01", "end": "2026-12-31"}


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser(
        ACTOR, frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    db = Mock()
    db.cursor.return_value.fetchone.return_value = None
    monkeypatch.setattr(school_meals, "open_mysql", lambda: nullcontext(db))
    image_status = Mock(return_value=("meal_schedule", "stored"))
    create = Mock()
    publish = Mock()
    monkeypatch.setattr(school_meals, "read_image_status", image_status)
    monkeypatch.setattr(school_meals, "read_child_meal_source", lambda *_args, **_kwargs: (0, None))
    monkeypatch.setattr(school_meals, "require_meal_source_child", Mock())
    monkeypatch.setattr(school_meals, "create_job_once", create)
    monkeypatch.setattr(school_meals, "publish_job", publish)
    with TestClient(app) as client:
        yield client, image_status, create, publish


def test_initial_photo_is_validated_and_published(api):
    client, image_status, create, publish = api

    def persist(connection, **kwargs):
        prepared = kwargs["prepare_new_job"](connection)
        # The request key covers the child; the job only needs the source.
        assert kwargs["request_payload"] == {**prepared, "child_id": CHILD}
        assert kwargs["reuse_active_job"](connection, json.dumps(prepared)) is None
        assert kwargs["graph"] == "school_meal"
        assert prepared == {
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

    def persist(connection, **kwargs):
        prepared = kwargs["prepare_new_job"](connection)
        return kwargs["reuse_active_job"](connection, json.dumps(prepared))

    create.side_effect = persist

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "IMAGE_NOT_FOUND"
    publish.assert_not_called()


def test_replay_skips_invalid_profile_photo_validation_and_dispatch(api, monkeypatch):
    client, image_status, _, publish = api
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = (
        json.dumps({"members": [{"kind": "child", "member_id": None}]}),
    )
    monkeypatch.setattr(school_meals, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(school_meals, "require_meal_source_child", require_meal_source_child)
    monkeypatch.setattr(school_meals, "create_job_once", creation.create_job_once)
    monkeypatch.setattr(
        creation,
        "claim_request_key",
        lambda _cursor, _scope, digest: (digest, json.dumps({"job_id": JOB})),
    )

    response = client.post(PATH, json=BODY, headers=HEADERS)

    assert response.status_code == 202 and response.json()["job_id"] == JOB
    connection.cursor.return_value.fetchone.assert_not_called()
    image_status.assert_not_called()
    publish.assert_not_called()


@pytest.mark.parametrize(
    ("selected", "institution_name", "expected"),
    [
        (MealSource("kindergarten", "우리 유치원", "photo:우리 유치원"), "우리 유치원", 202),
        (MealSource("kindergarten", "다른 유치원", "photo:다른 유치원"), "우리 유치원", 409),
        (ELEMENTARY_SOURCE, "우리  초등학교", 202),
        (ELEMENTARY_SOURCE, "다른 초등학교", 409),
    ],
)
def test_new_import_requires_the_configured_institution(
    api, monkeypatch, selected, institution_name, expected
):
    client, _, create, publish = api
    read_source = Mock(return_value=(1, selected))
    monkeypatch.setattr(school_meals, "read_child_meal_source", read_source)

    def persist(connection, **kwargs):
        client_payload = {**kwargs["request_payload"]}
        assert client_payload.pop("child_id") == CHILD
        assert client_payload["source_id"] == "photo:" + " ".join(institution_name.split())
        assert kwargs["prepare_new_job"](connection) == {
            **client_payload,
            "source_id": selected.source_id,
        }
        return JOB, True

    create.side_effect = persist
    response = client.post(
        PATH, json={**BODY, "institution_name": institution_name}, headers=HEADERS
    )

    assert response.status_code == expected
    read_source.assert_called_once_with(
        create.call_args.args[0], household_id=HOUSEHOLD, child_id=CHILD
    )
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


def test_neis_import_uses_the_selected_school_for_new_jobs(api, monkeypatch):
    client, image_status, create, publish = api
    read = Mock(return_value=(1, ELEMENTARY_SOURCE))
    monkeypatch.setattr(school_meals, "read_child_meal_source", read)

    def persist(connection, **kwargs):
        assert kwargs["graph"] == "school_meal"
        assert kwargs["request_payload"] == NEIS_BODY
        assert kwargs["prepare_new_job"](connection) == {
            **NEIS_JOB,
            "source_id": ELEMENTARY_SOURCE.source_id,
        }
        return JOB, True

    create.side_effect = persist
    response = client.post(PATH, json=NEIS_BODY, headers=HEADERS)

    assert response.status_code == 202
    assert response.json() == {"job_id": JOB, "status": "queued"}
    assert response.headers["Cache-Control"] == "no-store"
    image_status.assert_not_called()
    read.assert_called_once_with(create.call_args.args[0], household_id=HOUSEHOLD, child_id=CHILD)
    publish.assert_called_once_with(JOB)


@pytest.mark.parametrize("selected", [None, MealSource("daycare", "어린이집", "photo:어린이집")])
def test_neis_import_requires_a_selected_elementary_school(api, monkeypatch, selected):
    client, image_status, create, publish = api
    monkeypatch.setattr(school_meals, "read_child_meal_source", Mock(return_value=(0, selected)))
    create.side_effect = lambda connection, **kwargs: kwargs["prepare_new_job"](connection)

    response = client.post(PATH, json=NEIS_BODY, headers=HEADERS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "NEIS_MEAL_SOURCE_REQUIRED"
    image_status.assert_not_called()
    publish.assert_not_called()


@pytest.mark.parametrize(
    "extra",
    [
        {"start": "2026-12-32"},
        {"start": "20261201"},
        {"start": 1796083200},
        {"end": "2026-11-30"},
        {"end": "2027-12-02"},
        {"source_id": "neis:B10:7654321"},
    ],
)
def test_neis_import_rejects_invalid_dates_and_client_source(api, extra):
    client, _, create, publish = api

    assert client.post(PATH, json={**NEIS_BODY, **extra}, headers=HEADERS).status_code == 422
    create.assert_not_called()
    publish.assert_not_called()


def test_new_request_key_reuses_active_import_without_publish(api):
    client, image_status, create, publish = api

    def persist(connection, **kwargs):
        prepared = kwargs["prepare_new_job"](connection)
        connection.cursor.return_value.fetchone.return_value = (JOB,)
        return kwargs["reuse_active_job"](connection, json.dumps(prepared)), False

    create.side_effect = persist
    response = client.post(PATH, json=BODY, headers=HEADERS)
    assert response.status_code == 202 and response.json()["job_id"] == JOB
    image_status.assert_not_called()
    publish.assert_not_called()


def test_import_needs_a_child_of_the_household(api, monkeypatch):
    client, _, _, publish = api
    body = {key: value for key, value in NEIS_BODY.items() if key != "child_id"}
    assert client.post(PATH, json=body, headers=HEADERS).status_code == 422

    connection = Mock()
    connection.cursor.return_value.fetchone.side_effect = [
        (HOUSEHOLD,),
        (json.dumps({"members": [{"kind": "child", "member_id": str(uuid4())}]}),),
    ]
    monkeypatch.setattr(school_meals, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(school_meals, "require_meal_source_child", require_meal_source_child)
    monkeypatch.setattr(school_meals, "create_job_once", creation.create_job_once)
    monkeypatch.setattr(
        creation, "claim_request_key", lambda _cursor, _scope, digest: (digest, None)
    )
    response = client.post(PATH, json=NEIS_BODY, headers=HEADERS)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "CHILD_NOT_FOUND"
    assert response.headers["Cache-Control"] == "no-store"
    connection.rollback.assert_called_once()
    publish.assert_not_called()


def test_siblings_at_one_school_share_the_job_payload(api, monkeypatch):
    client, _, create, _ = api
    monkeypatch.setattr(
        school_meals, "read_child_meal_source", Mock(return_value=(1, ELEMENTARY_SOURCE))
    )
    prepared = []

    def persist(connection, **kwargs):
        prepared.append((kwargs["request_payload"], kwargs["prepare_new_job"](connection)))
        return JOB, True

    create.side_effect = persist
    sibling = str(uuid4())
    client.post(PATH, json=NEIS_BODY, headers=HEADERS)
    client.post(PATH, json={**NEIS_BODY, "child_id": sibling}, headers=HEADERS)

    (first_key, first_job), (second_key, second_job) = prepared
    assert first_key != second_key  # a reused request key with another child is a conflict
    assert first_job == second_job  # same active job can be reused for the same school


@pytest.mark.parametrize("body", [BODY, NEIS_BODY])
def test_invalid_profile_stops_new_import_before_publishing(api, monkeypatch, body):
    client, image_status, _, publish = api
    connection = Mock()
    connection.cursor.return_value.fetchone.side_effect = [
        (HOUSEHOLD,),
        (json.dumps({"members": [{"kind": "child", "member_id": None}]}),),
    ]
    monkeypatch.setattr(school_meals, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(school_meals, "require_meal_source_child", require_meal_source_child)
    monkeypatch.setattr(school_meals, "create_job_once", creation.create_job_once)
    monkeypatch.setattr(
        creation, "claim_request_key", lambda _cursor, _scope, digest: (digest, None)
    )
    create_job = Mock()
    monkeypatch.setattr(creation, "create_queued_job", create_job)

    response = client.post(PATH, json=body, headers=HEADERS)

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "MEAL_SOURCE_PROFILE_INVALID"
    assert response.headers["Cache-Control"] == "no-store"
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    create_job.assert_not_called()
    image_status.assert_not_called()
    publish.assert_not_called()
