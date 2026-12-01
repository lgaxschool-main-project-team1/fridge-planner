from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import invitations as household_invitations
from app.api.main import app
from app.db.households.invitations import IssuedInvitation


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def signed_in(monkeypatch, tmp_path):
    user = AuthenticatedUser(str(uuid4()), frozenset())
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    key_file = tmp_path / "invitation.key"
    key_file.write_bytes(b"x" * 32)
    monkeypatch.setenv("ONEEAT_INVITATION_KEY_FILE", str(key_file))
    return user


def test_invitation_requires_authentication(client):
    response = client.post(f"/v1/households/{uuid4()}/invitations", json={"role": "member"})
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize(
    ("role", "key", "code"),
    [
        ("parent", str(uuid4()), "VALIDATION_ERROR"),
        ("member", None, "INVALID_IDEMPOTENCY_KEY"),
    ],
)
def test_invitation_validates_role_and_key(client, signed_in, role, key, code):
    response = client.post(
        f"/v1/households/{uuid4()}/invitations",
        json={"role": role},
        headers={"Idempotency-Key": key} if key else {},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (household_invitations.InvitationForbidden, 403, "FORBIDDEN"),
        (household_invitations.InvitationHouseholdNotFound, 404, "HOUSEHOLD_NOT_FOUND"),
        (household_invitations.InvitationKeyConflict, 409, "IDEMPOTENCY_CONFLICT"),
        (OSError, 503, "INVITATION_STORE_UNAVAILABLE"),
    ],
)
def test_invitation_maps_storage_result(client, signed_in, monkeypatch, failure, status, code):
    @contextmanager
    def connection():
        yield object()

    def issue(*args, **kwargs):
        raise failure

    monkeypatch.setattr(household_invitations, "open_mysql", connection)
    monkeypatch.setattr(household_invitations, "issue_member_invitation_once", issue)
    response = client.post(
        f"/v1/households/{uuid4()}/invitations",
        json={"role": "member"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == status
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == code


def test_invitation_returns_token_and_expiration_without_caching(client, signed_in, monkeypatch):
    household_id, key = uuid4(), uuid4()
    invitation = IssuedInvitation(str(uuid4()), "test-token", datetime(2026, 12, 1, tzinfo=UTC))
    connection_object = object()

    @contextmanager
    def connection():
        yield connection_object

    def issue(connection, *, household_id, user_id, request_key, signing_key):
        assert connection is connection_object
        assert user_id == signed_in.user_id
        assert signing_key == b"x" * 32
        assert (household_id, request_key) == (str(expected_household), key)
        return invitation

    expected_household = household_id
    monkeypatch.setattr(household_invitations, "open_mysql", connection)
    monkeypatch.setattr(household_invitations, "issue_member_invitation_once", issue)
    response = client.post(
        f"/v1/households/{household_id}/invitations",
        json={"role": "member"},
        headers={"Idempotency-Key": str(key)},
    )
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "invitation_id": invitation.invitation_id,
        "token": "test-token",
        "expires_at": "2026-12-01T00:00:00Z",
        "role": "member",
    }
