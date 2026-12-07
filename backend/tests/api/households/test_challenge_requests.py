from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.households import challenge_requests as challenge
from app.api.main import app

HOUSEHOLD = str(uuid4())
ROUTE = f"/v1/households/{HOUSEHOLD}/challenge/requests"


def test_parent_can_submit_and_read_only_review_fields(monkeypatch):
    parent = AuthenticatedUser(
        str(uuid4()), frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: parent)
    monkeypatch.setattr(challenge, "open_mysql", nullcontext)
    submission = {
        "vegetable": "보라별잎",
        "status": "pending_review",
        "ingredient_id": None,
        "rejection_reason": None,
        "submitted_at": datetime.now(UTC),
        "raw_name": " private input ",
        "household_id": HOUSEHOLD,
    }
    save = Mock(return_value=submission)
    monkeypatch.setattr(challenge, "request_vegetable_review", save)
    monkeypatch.setattr(challenge, "list_requests", Mock(return_value=[submission]))
    with TestClient(app) as client:
        response = client.post(ROUTE, json={"name": " 보라별잎 "})
        assert response.status_code == 202
        assert response.headers["Cache-Control"] == "no-store"
        assert client.get(ROUTE).json() == [response.json()]
    assert save.call_args.kwargs["raw_name"] == " 보라별잎 "
    assert "raw_name" not in response.json()
    assert "household_id" not in response.json()


def test_member_cannot_submit_or_read(monkeypatch):
    user = AuthenticatedUser(str(uuid4()), frozenset({HOUSEHOLD}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    connect = Mock()
    monkeypatch.setattr(challenge, "open_mysql", connect)
    with TestClient(app) as client:
        assert client.post(ROUTE, json={"name": "보라별잎"}).status_code == 403
        assert client.get(ROUTE).status_code == 403
    connect.assert_not_called()


def test_rejection_returns_reason_without_raw_name(monkeypatch):
    parent = AuthenticatedUser(
        str(uuid4()), frozenset({HOUSEHOLD}), (HouseholdMembership(HOUSEHOLD, "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: parent)
    monkeypatch.setattr(challenge, "open_mysql", nullcontext)
    monkeypatch.setattr(
        challenge,
        "request_vegetable_review",
        Mock(side_effect=challenge.VegetableNotAccepted("blocked")),
    )
    with TestClient(app) as client:
        response = client.post(ROUTE, json={"name": "private value"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "CHALLENGE_REQUEST_UNAVAILABLE"
    assert response.json()["error"]["fields"] == [{"loc": ["body", "name"], "type": "blocked"}]
    assert "private value" not in response.text
