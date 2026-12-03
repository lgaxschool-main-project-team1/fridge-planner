from contextlib import nullcontext
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import consents
from app.api.main import app
from app.db.households.consents import ConsentChoices, ConsentState

CHOICES = {
    "service_use": True,
    "allergy_sensitive_data": False,
    "product_improvement": False,
    "partner_display": False,
}


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def signed_in(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(consents, "open_mysql", nullcontext)
    monkeypatch.setenv("ONEEAT_CONSENT_POLICY_VERSION", "consent-v1")
    return user


@pytest.mark.parametrize("method", ["GET", "PUT"])
def test_consents_require_authentication(client, method):
    options = {"json": {**CHOICES, "expected_version": 0}} if method == "PUT" else {}
    response = client.request(method, f"/v1/households/{uuid4()}/consents", **options)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_read_returns_current_consents_without_caching(client, signed_in, monkeypatch):
    household_id = str(uuid4())

    def read(_connection, *, household_id, user_id):
        assert (household_id, user_id) == (expected_household_id, signed_in.user_id)
        return ConsentState(0, ConsentChoices())

    expected_household_id = household_id
    monkeypatch.setattr(consents, "read_household_consents", read)
    response = client.get(f"/v1/households/{household_id}/consents")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "household_id": household_id,
        "version": 0,
        "policy_version": None,
        **dict.fromkeys(CHOICES, False),
    }


def test_update_keeps_sensitive_consent_separate(client, signed_in, monkeypatch):
    expected_household_id = str(uuid4())

    def update(_connection, *, household_id, user_id, expected_version, choices, policy_version):
        assert (household_id, user_id) == (expected_household_id, signed_in.user_id)
        assert expected_version == 0
        assert choices == ConsentChoices(service_use=True)
        assert policy_version == "consent-v1"
        return ConsentState(1, choices, policy_version)

    monkeypatch.setattr(consents, "update_household_consents", update)
    response = client.put(
        f"/v1/households/{expected_household_id}/consents",
        json={**CHOICES, "expected_version": 0},
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "household_id": expected_household_id,
        "version": 1,
        "policy_version": "consent-v1",
        **CHOICES,
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [("expected_version", -1), ("expected_version", True), ("service_use", "true")],
)
def test_update_rejects_invalid_values(client, signed_in, field, value):
    request = {**CHOICES, "expected_version": 0, field: value}
    response = client.put(f"/v1/households/{uuid4()}/consents", json=request)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.parametrize(
    ("method", "failure", "status", "code"),
    [
        ("GET", consents.HouseholdConsentNotFound, 404, "HOUSEHOLD_NOT_FOUND"),
        ("PUT", consents.HouseholdConsentNotFound, 404, "HOUSEHOLD_NOT_FOUND"),
        ("PUT", consents.HouseholdConsentForbidden, 403, "FORBIDDEN"),
        ("PUT", consents.HouseholdConsentVersionConflict, 409, "VERSION_CONFLICT"),
        ("PUT", OSError, 503, "CONSENT_STORE_UNAVAILABLE"),
    ],
)
def test_consents_map_storage_errors(client, signed_in, monkeypatch, method, failure, status, code):
    def fail(*args, **kwargs):
        raise failure

    name = "read_household_consents" if method == "GET" else "update_household_consents"
    monkeypatch.setattr(consents, name, fail)
    options = {"json": {**CHOICES, "expected_version": 0}} if method == "PUT" else {}
    response = client.request(method, f"/v1/households/{uuid4()}/consents", **options)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code

    operation = app.openapi()["paths"]["/v1/households/{hid}/consents"][method.lower()]
    declared = operation["responses"][str(response.status_code)]
    assert declared["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }


@pytest.mark.parametrize(
    "field", ["allergy_sensitive_data", "product_improvement", "partner_display"]
)
def test_optional_consent_requires_service_use(client, signed_in, monkeypatch, field):
    def unexpected_write(*args, **kwargs):
        pytest.fail("Invalid consent combination must not write")

    monkeypatch.setattr(consents, "update_household_consents", unexpected_write)
    response = client.put(
        f"/v1/households/{uuid4()}/consents",
        json={**CHOICES, "expected_version": 0, "service_use": False, field: True},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert set(error) == {"code", "message", "request_id"}
    assert error["code"] == "SERVICE_CONSENT_REQUIRED"


def test_consent_write_requires_server_policy_version(client, signed_in, monkeypatch):
    monkeypatch.delenv("ONEEAT_CONSENT_POLICY_VERSION")
    response = client.put(
        f"/v1/households/{uuid4()}/consents", json={**CHOICES, "expected_version": 0}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "CONSENT_POLICY_UNAVAILABLE"


def test_client_cannot_supply_policy_version(client, signed_in):
    response = client.put(
        f"/v1/households/{uuid4()}/consents",
        json={**CHOICES, "expected_version": 0, "policy_version": "client-invented"},
    )
    assert response.status_code == 422
    assert "client-invented" not in response.text
