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
    assert response.headers["X-Request-ID"] == error["request_id"]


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

    # Starlette re-raises after sending the response. This test checks the
    # client response and our application record, independently of ASGI server logs.
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/me?value=test-private-query")

    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "INTERNAL_SERVER_ERROR"
    assert UUID(error["request_id"]).version == 4
    assert private_detail not in response.text
    records = [record.getMessage() for record in caplog.records if record.name == "app.api.errors"]
    assert records == [
        f"Unhandled API error request_id={error['request_id']} "
        "exception_type=RuntimeError method=GET route=/v1/me"
    ]
    assert response.headers["X-Request-ID"] == error["request_id"]


def test_successful_requests_receive_distinct_request_ids():
    with TestClient(app) as client:
        first = client.get("/health", headers={"X-Request-ID": "client-supplied"})
        second = client.get("/health")

    assert first.status_code == second.status_code == 200
    first_id = first.headers["X-Request-ID"]
    second_id = second.headers["X-Request-ID"]
    assert UUID(first_id).version == UUID(second_id).version == 4
    assert first_id != second_id


def test_unauthenticated_response_logs_the_same_request_id(caplog):
    with TestClient(app) as client:
        response = client.get("/v1/me")

    assert response.status_code == 401
    request_id = response.headers["X-Request-ID"]
    assert response.json()["error"]["request_id"] == request_id
    records = [record for record in caplog.records if record.name == "app.api.request_id"]
    assert [(record.levelname, record.getMessage()) for record in records] == [
        ("WARNING", f"API error request_id={request_id} status=401 method=GET route=/v1/me")
    ]
