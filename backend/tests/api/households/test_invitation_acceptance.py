from contextlib import nullcontext
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import invitation_acceptance
from app.api.main import app

TOKEN = "a" * 43
PATH = "/v1/invitations/accept"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def signed_in(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    return user


def test_acceptance_requires_authentication(client):
    response = client.post(PATH, json={"token": TOKEN})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("token", "headers", "code"),
    [
        ("invalid-token", {"Idempotency-Key": str(uuid4())}, "VALIDATION_ERROR"),
        (TOKEN, {}, "INVALID_IDEMPOTENCY_KEY"),
    ],
)
def test_acceptance_validates_token_and_key(client, signed_in, token, headers, code):
    response = client.post(PATH, json={"token": token}, headers=headers)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert token not in response.text


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (invitation_acceptance.InvitationUnavailable, 404, "INVITATION_NOT_FOUND"),
        (invitation_acceptance.InvitationAlreadyMember, 409, "ALREADY_MEMBER"),
        (invitation_acceptance.InvitationMembershipRevoked, 409, "MEMBERSHIP_REVOKED"),
        (invitation_acceptance.InvitationKeyConflict, 409, "IDEMPOTENCY_CONFLICT"),
        (OSError, 503, "INVITATION_STORE_UNAVAILABLE"),
    ],
)
def test_acceptance_maps_storage_errors(client, signed_in, monkeypatch, failure, status, code):
    def accept(*args, **kwargs):
        raise failure

    monkeypatch.setattr(invitation_acceptance, "open_mysql", nullcontext)
    monkeypatch.setattr(invitation_acceptance, "accept_invitation_once", accept)
    response = client.post(PATH, json={"token": TOKEN}, headers={"Idempotency-Key": str(uuid4())})

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["Cache-Control"] == "no-store"
    assert TOKEN not in response.text


def test_acceptance_returns_membership_without_caching(client, signed_in, monkeypatch):
    household_id = str(uuid4())
    key = uuid4()

    def accept(_connection, *, user_id, token, request_key):
        assert (user_id, token, request_key) == (signed_in.user_id, TOKEN, key)
        return household_id, "member"

    monkeypatch.setattr(invitation_acceptance, "open_mysql", nullcontext)
    monkeypatch.setattr(invitation_acceptance, "accept_invitation_once", accept)
    response = client.post(PATH, json={"token": TOKEN}, headers={"Idempotency-Key": str(key)})

    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"household_id": household_id, "role": "member"}
