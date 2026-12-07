from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import appliances
from app.api.auth import AuthenticatedUser, HouseholdMembership, get_authenticated_user
from app.api.main import app

HOUSEHOLD, PLAN, USER = uuid4(), uuid4(), uuid4()
BASE = f"/v1/households/{HOUSEHOLD}"
ROUTE = f"{BASE}/dinner-plans/{PLAN}/oven-preheat"


def set_role(monkeypatch, role):
    user = AuthenticatedUser(
        str(USER), frozenset({str(HOUSEHOLD)}), (HouseholdMembership(str(HOUSEHOLD), role),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)


def test_member_can_see_mock_capability_but_cannot_request_preheat(monkeypatch):
    set_role(monkeypatch, "member")
    simulate = Mock()
    monkeypatch.setattr(appliances, "_simulate_preheat", simulate)
    with TestClient(app) as client:
        response = client.get(f"{BASE}/appliances")
        assert response.json() == {"oven": {"preheat_supported": True, "source": "team_mock"}}
        assert response.headers["Cache-Control"] == "no-store"
        assert client.post(ROUTE).status_code == 403
        assert client.get(f"/v1/households/{uuid4()}/appliances").status_code == 404
    simulate.assert_not_called()


def test_parent_must_use_an_approved_plan_and_provide_a_request_key(monkeypatch):
    set_role(monkeypatch, "parent")
    simulate = Mock(side_effect=appliances.PlanNotApproved)
    monkeypatch.setattr(appliances, "_simulate_preheat", simulate)
    with TestClient(app) as client:
        assert client.post(ROUTE).status_code == 422
        simulate.assert_not_called()
        response = client.post(ROUTE, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OVEN_PLAN_NOT_APPROVED"


def test_mock_preheat_receipt_reuses_result_and_rejects_another_plan(monkeypatch):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = ("approved",)
    monkeypatch.setattr(appliances, "open_mysql", lambda: nullcontext(connection))
    receipts = {}

    def claim(_, scope, fingerprint):
        return receipts.get(scope, (fingerprint, None))

    def save(_, scope, result):
        from hashlib import sha256

        receipts[scope] = (
            sha256(PLAN.bytes).digest(),
            appliances.PreheatResult.model_validate(result).model_dump_json(),
        )

    monkeypatch.setattr(appliances, "claim_request_key", claim)
    monkeypatch.setattr(appliances, "save_request_result", save)
    key = uuid4()

    first = appliances._simulate_preheat(str(USER), str(HOUSEHOLD), PLAN, key)
    assert appliances._simulate_preheat(str(USER), str(HOUSEHOLD), PLAN, key) == first
    assert first.status == "simulated" and first.source == "team_mock"
    assert cursor.execute.call_count == 1
    with pytest.raises(appliances.PreheatKeyConflict):
        appliances._simulate_preheat(str(USER), str(HOUSEHOLD), uuid4(), key)
    connection.rollback.assert_called_once()
