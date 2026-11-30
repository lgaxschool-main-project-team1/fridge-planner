from uuid import UUID

from fastapi.testclient import TestClient

from app.api.auth import get_authenticated_user
from app.api.main import app


def test_unknown_route_returns_common_404():
    with TestClient(app) as client:
        response = client.get("/missing-route")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert UUID(error["request_id"]).version == 4


def test_unsupported_method_returns_common_405_and_preserves_allow():
    with TestClient(app) as client:
        response = client.post("/health")

    assert response.status_code == 405
    assert response.headers["Allow"] == "GET"
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_unexpected_error_returns_common_500_with_logged_request_id(monkeypatch, caplog):
    private_detail = "test-private-detail"

    def fail_authentication():
        raise RuntimeError(private_detail)

    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, fail_authentication)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/me")

    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_SERVER_ERROR"
    assert UUID(error["request_id"]).version == 4
    assert error["request_id"] in caplog.text
    assert private_detail not in response.text
    assert private_detail not in caplog.text
