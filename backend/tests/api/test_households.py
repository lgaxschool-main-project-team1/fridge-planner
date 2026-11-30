from contextlib import contextmanager
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import households
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def signed_in(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    return user


def test_create_requires_authentication(client):
    response = client.post("/v1/households", json={"display_name": "우리 집"})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("name", "key", "code"),
    [
        ("우리 집", None, "INVALID_IDEMPOTENCY_KEY"),
        ("우리 집", "not-a-uuid", "INVALID_IDEMPOTENCY_KEY"),
        ("   ", str(uuid4()), "VALIDATION_ERROR"),
        ("가" * 101, str(uuid4()), "VALIDATION_ERROR"),
    ],
)
def test_create_rejects_invalid_input(client, signed_in, name, key, code):
    headers = {"Idempotency-Key": key} if key is not None else {}
    response = client.post("/v1/households", json={"display_name": name}, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


def test_create_returns_conflict_for_reused_key_with_different_input(
    client, signed_in, monkeypatch
):
    @contextmanager
    def connection():
        yield object()

    def conflicting_creation(*args, **kwargs):
        raise households.HouseholdCreationConflict

    monkeypatch.setattr(households, "open_mysql", connection)
    monkeypatch.setattr(households, "create_household_once", conflicting_creation)
    response = client.post(
        "/v1/households",
        json={"display_name": "우리 집"},
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_create_logs_store_failure_and_returns_safe_503(client, signed_in, monkeypatch, caplog):
    def unavailable_mysql():
        raise OSError("test store failure")

    monkeypatch.setattr(households, "open_mysql", unavailable_mysql)
    response = client.post(
        "/v1/households",
        json={"display_name": "우리 집"},
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "HOUSEHOLD_STORE_UNAVAILABLE"
    assert "test store failure" not in response.text
    assert any(
        record.name == "app.api.households"
        and record.getMessage() == "household store unavailable"
        and record.exc_info
        for record in caplog.records
    )
