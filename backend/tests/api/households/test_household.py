from contextlib import contextmanager, nullcontext
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import household as households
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


def test_revoke_requires_authentication(client):
    response = client.delete(f"/v1/households/{uuid4()}/members/{uuid4()}")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (None, 204, None),
        (households.HouseholdMembershipNotFound, 404, "MEMBER_NOT_FOUND"),
        (households.HouseholdRevocationForbidden, 403, "FORBIDDEN"),
        (OSError, 503, "HOUSEHOLD_STORE_UNAVAILABLE"),
    ],
)
def test_revoke_member(client, signed_in, monkeypatch, failure, status, code):
    expected_household_id, expected_member_id = str(uuid4()), str(uuid4())

    def revoke(_connection, *, household_id, parent_id, member_id):
        assert (household_id, parent_id, member_id) == (
            expected_household_id,
            signed_in.user_id,
            expected_member_id,
        )
        if failure is not None:
            raise failure

    monkeypatch.setattr(households, "open_mysql", nullcontext)
    monkeypatch.setattr(households, "revoke_household_member", revoke)
    response = client.delete(f"/v1/households/{expected_household_id}/members/{expected_member_id}")

    assert response.status_code == status
    if code is None:
        assert response.content == b""
    else:
        assert response.json()["error"]["code"] == code


def test_detail_requires_authentication(client):
    response = client.get(f"/v1/households/{uuid4()}")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("status", [200, 403, 404])
def test_household_detail(client, signed_in, monkeypatch, status):
    household_id = str(uuid4())

    @contextmanager
    def connection():
        yield object()

    def read_detail(_connection, *, household_id, user_id):
        assert user_id == signed_in.user_id
        if status == 403:
            raise households.HouseholdDetailForbidden
        if status == 404:
            return None
        return "우리 집", [(user_id, None, "parent")]

    monkeypatch.setattr(households, "open_mysql", connection)
    monkeypatch.setattr(households, "read_household_detail", read_detail)
    response = client.get(f"/v1/households/{household_id}")

    assert response.status_code == status
    if status == 200:
        assert response.json() == {
            "household_id": household_id,
            "display_name": "우리 집",
            "members": [{"member_id": signed_in.user_id, "nickname": None, "role": "parent"}],
        }
    else:
        assert response.json()["error"]["code"] == (
            "FORBIDDEN" if status == 403 else "HOUSEHOLD_NOT_FOUND"
        )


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
        record.name == "app.api.households.household"
        and record.getMessage() == "household store unavailable"
        and record.exc_info
        for record in caplog.records
    )


def test_create_trims_name_and_returns_parent_membership(client, signed_in, monkeypatch):
    household_id, key = uuid4(), uuid4()
    monkeypatch.setattr(households, "open_mysql", nullcontext)

    def create(_db, *, user_id, display_name, request_key):
        assert (user_id, display_name, request_key) == (signed_in.user_id, "우리 집", key)
        return str(household_id)

    monkeypatch.setattr(households, "create_household_once", create)
    response = client.post(
        "/v1/households",
        json={"display_name": "  우리 집  "},
        headers={"Idempotency-Key": str(key)},
    )
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "household_id": str(household_id),
        "display_name": "우리 집",
        "role": "parent",
    }


def test_household_path_ids_are_validated_before_db_access(client, signed_in, monkeypatch):
    def reject_db_access():
        raise AssertionError("Malformed UUID must be rejected before database access")

    monkeypatch.setattr(households, "open_mysql", reject_db_access)
    assert client.get("/v1/households/not-a-uuid").status_code == 422
    assert client.delete(f"/v1/households/{uuid4()}/members/not-a-uuid").status_code == 422


def test_detail_normalizes_uppercase_id_and_disables_caching(client, signed_in, monkeypatch):
    household_id = str(uuid4())
    monkeypatch.setattr(households, "open_mysql", nullcontext)

    def detail(_db, **params):
        assert params["household_id"] == household_id
        return "우리 집", []

    monkeypatch.setattr(households, "read_household_detail", detail)
    response = client.get(f"/v1/households/{household_id.upper()}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("error", [KeyError("missing"), ValueError("invalid")])
def test_database_configuration_error_returns_503(client, signed_in, monkeypatch, error):
    @contextmanager
    def unopened():
        raise error
        yield

    monkeypatch.setattr(households, "open_mysql", unopened)
    response = client.get(f"/v1/households/{uuid4()}")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "HOUSEHOLD_STORE_UNAVAILABLE"
