from uuid import UUID

from fastapi.testclient import TestClient

from app.api import jobs, main
from app.api.request_context import RequestIDFilter


def test_validation_error_reuses_request_id():
    with TestClient(main.app) as client:
        response = client.post("/v1/auth/kakao", json={})

    assert response.status_code == 422
    error = response.json()["error"]
    request_id = response.headers["X-Request-ID"]
    assert UUID(request_id).version == 4
    assert error["request_id"] == request_id
    assert error["code"] == "VALIDATION_ERROR"


def test_job_store_outage_reuses_request_id_in_response_and_logs(monkeypatch, caplog):
    caplog.handler.addFilter(RequestIDFilter())

    def unavailable_mysql():
        raise OSError("test store unavailable")

    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", unavailable_mysql)
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({"household-test"}),
    )

    with TestClient(main.app) as client:
        response = client.get("/v1/households/household-test/jobs/job-test")

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    error = response.json()["error"]
    request_id = response.headers["X-Request-ID"]
    assert UUID(request_id).version == 4
    assert error["request_id"] == request_id
    assert error["code"] == "JOB_STORE_UNAVAILABLE"

    records = {
        (record.name, record.levelname, record.request_id, record.getMessage())
        for record in caplog.records
    }
    assert ("app.api.jobs", "ERROR", request_id, "job store unavailable") in records
    assert (
        "app.api.request_context",
        "WARNING",
        request_id,
        "API error status=503 method=GET route=/v1/households/{hid}/jobs/{job_id}",
    ) in records
