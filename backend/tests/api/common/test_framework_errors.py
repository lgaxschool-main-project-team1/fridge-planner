import logging
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from fastapi.testclient import TestClient

from app.api.auth import get_authenticated_user
from app.api.main import app


def test_unknown_route_returns_common_404():
    with TestClient(app) as client:
        response = client.get("/missing-route")

    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    assert error["code"] == "NOT_FOUND"
    assert UUID(error["request_id"]).version == 4
    assert response.headers["X-Request-ID"] == error["request_id"]


def test_unsupported_method_returns_common_405_and_preserves_allow():
    with TestClient(app) as client:
        response = client.post("/health")

    assert response.status_code == 405
    assert response.headers["Cache-Control"] == "no-store"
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
    records = [record for record in caplog.records if record.name == "app.api.errors"]
    assert [(record.request_id, record.getMessage()) for record in records] == [
        (
            error["request_id"],
            "Unhandled API error exception_type=RuntimeError method=GET route=/v1/me",
        )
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
    from app.api.request_context import RequestIDFilter

    caplog.handler.addFilter(RequestIDFilter())
    caplog.set_level(logging.INFO, logger="app.api.request_context")
    with TestClient(app) as client:
        response = client.get("/v1/me")

    assert response.status_code == 401
    request_id = response.headers["X-Request-ID"]
    assert response.json()["error"]["request_id"] == request_id
    records = [record for record in caplog.records if record.name == "app.api.request_context"]
    assert [(record.levelname, record.request_id, record.getMessage()) for record in records] == [
        ("INFO", request_id, "API error status=401 method=GET route=/v1/me")
    ]


def test_logging_configuration_formats_library_warning_with_request_id():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import json
import logging
import logging.config
from pathlib import Path

from app.api.request_context import current_request_id

logging.config.dictConfig(json.loads(Path("logging.json").read_text()))
current_request_id.set("test-request-id")
logging.getLogger("example.library").warning("library warning")
""",
        ],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True,
        text=True,
        check=True,
    )
    assert (
        result.stderr.count("WARNING example.library request_id=test-request-id library warning")
        == 1
    )
