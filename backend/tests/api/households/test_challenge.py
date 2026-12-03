from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.households import challenge
from app.api.main import app
from app.auth.membership_reader import HouseholdMembership


def test_parent_reads_empty_challenge_with_reviewed_options(monkeypatch):
    hid = str(uuid4())
    user = AuthenticatedUser(str(uuid4()), frozenset({hid}), (HouseholdMembership(hid, "parent"),))
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = None
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setattr(challenge, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(
        challenge, "read_profile_menu_conditions", lambda *a, **k: {"allergy_status": "unknown"}
    )
    with TestClient(app) as client:
        response = client.get(f"/v1/households/{hid}/challenge")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["current"] is None
    assert response.json()["version"] == 0
    assert response.json()["options"]["status"] == "allergy_unconfirmed"


def test_challenge_picker_denies_non_parent(monkeypatch):
    hid = str(uuid4())
    user = AuthenticatedUser(str(uuid4()), frozenset({hid}), (HouseholdMembership(hid, "member"),))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    store = Mock()
    monkeypatch.setattr(challenge, "open_mysql", store)
    with TestClient(app) as client:
        assert client.get(f"/v1/households/{hid}/challenge").status_code == 403
        response = client.put(
            f"/v1/households/{hid}/challenge",
            json={"expected_version": 0, "vegetable": "브로콜리"},
        )
    assert response.status_code == 403
    store.assert_not_called()
