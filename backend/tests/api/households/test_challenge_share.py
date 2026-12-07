from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.households import challenge
from app.api.main import app

HOUSEHOLD = uuid4()
CURRENT = {
    "vegetable": "브로콜리",
    "start_date": "2026-10-01",
    "version": 3,
    "previous_vegetables": ["당근"],
}


def test_share_card_returns_only_shareable_fields_for_current_challenge(monkeypatch):
    user = AuthenticatedUser(
        str(uuid4()), frozenset({str(HOUSEHOLD)}), (HouseholdMembership(str(HOUSEHOLD), "parent"),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (2,)
    monkeypatch.setattr(challenge, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(challenge, "read_challenge", lambda *_: CURRENT)
    child = str(uuid4())
    monkeypatch.setattr(challenge, "read_recommendation_child_ids", lambda *_, **__: [child])
    settings = challenge._settings(HOUSEHOLD, CURRENT)

    with TestClient(app) as client:
        route = f"/v1/households/{HOUSEHOLD}/challenges"
        response = client.post(f"{route}/{settings.challenge_id}/share-card")
        assert client.post(f"{route}/{uuid4()}/share-card").status_code == 404

    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "title": "원잇 채소 한 입 도전",
        "vegetable": "브로콜리",
        "tasted_days": 2,
    }
    assert cursor.execute.call_count == 1
    assert cursor.execute.call_args.args[1][3] == (child,)
    monkeypatch.setattr(
        challenge, "read_recommendation_child_ids", Mock(side_effect=KeyError("private field"))
    )
    with TestClient(app) as client:
        invalid = client.post(f"{route}/{settings.challenge_id}/share-card")
    assert invalid.status_code == 500
    assert invalid.json()["error"]["code"] == "CHALLENGE_PROFILE_INVALID"
    assert invalid.headers["Cache-Control"] == "no-store"
    assert "private field" not in invalid.text


def test_members_cannot_prepare_share_card(monkeypatch):
    member = AuthenticatedUser(str(uuid4()), frozenset({str(HOUSEHOLD)}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: member)
    connect = Mock()
    monkeypatch.setattr(challenge, "open_mysql", connect)
    with TestClient(app) as client:
        route = f"/v1/households/{HOUSEHOLD}/challenges/{uuid4()}/share-card"
        assert client.post(route).status_code == 403
    connect.assert_not_called()
