import threading
import time
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api import jobs, main
from app.graphs.runner import InMemoryJobLedger, JobRecord


@pytest.fixture
def client(monkeypatch):
    ledger = InMemoryJobLedger()
    ledger.create_if_absent(
        JobRecord(
            job_id="job-1",
            household_id="home-1",
            graph="dinner_plan",
            status="done",
            version=3,
            result_status="held",
        )
    )
    monkeypatch.setattr(jobs, "job_ledger", ledger)

    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture
def authenticated_client(client, monkeypatch):
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({"home-1"}),
    )
    return client


def test_job_lookup_requires_authentication(client):
    response = client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_member_can_read_own_household_job(authenticated_client):
    response = authenticated_client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {
        "job_id": "job-1",
        "graph": "dinner_plan",
        "status": "completed",
        "version": 3,
        "pending_input": None,
        "result_status": "held",
        "result": None,
    }


def test_waiting_job_returns_pending_input_type(authenticated_client):
    jobs.job_ledger.create_if_absent(
        JobRecord(
            job_id="job-2",
            household_id="home-1",
            graph="dinner_plan",
            status="waiting",
            version=4,
            pending={"kind": "approve_plan", "plan": {"combination_id": "combo-1"}},
        )
    )

    response = authenticated_client.get("/v1/households/home-1/jobs/job-2")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["status"] == "needs_input"
    assert body["pending_input"] == {
        "type": "approve_plan",
        "plan": {"combination_id": "combo-1"},
    }
    assert body["result"] is None


@pytest.mark.parametrize(
    "path",
    [
        "/v1/households/home-2/jobs/job-1",
        "/v1/households/home-1/jobs/missing",
    ],
)
def test_job_lookup_returns_not_found(authenticated_client, path):
    response = authenticated_client.get(path)

    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_job_id_cannot_be_used_through_another_household(client, monkeypatch):
    monkeypatch.setitem(
        main.app.dependency_overrides,
        jobs.get_authorized_household_ids,
        lambda: frozenset({"home-2"}),
    )

    response = client.get("/v1/households/home-2/jobs/job-1")

    assert response.status_code == 404
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


@pytest.mark.parametrize(
    "status,cleanup_fails,expected_calls",
    [("completed", False, 1), ("completed", True, 1), ("running", False, 0)],
)
def test_meal_job_poll_attempts_photo_cleanup_before_returning(
    authenticated_client, monkeypatch, status, cleanup_fails, expected_calls
):
    connection = Mock()
    summary = {
        "job_id": "job-1",
        "graph": "meal_record",
        "status": status,
        "version": 1,
        "pending_input": None,
        "result_status": "approved" if status == "completed" else None,
        "result": None,
    }
    cleanup = Mock(side_effect=OSError if cleanup_fails else None)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "photos")
    monkeypatch.setattr(jobs, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(jobs, "read_mysql_job_summary", Mock(return_value=summary))
    monkeypatch.setattr(jobs, "cleanup_meal_photos", cleanup)

    response = authenticated_client.get("/v1/households/home-1/jobs/job-1")

    assert response.status_code == 200
    assert response.json()["status"] == status
    assert cleanup.call_count == expected_calls
    if expected_calls:
        cleanup.assert_called_once_with(
            connection, bucket="photos", limit=1, completed_plate_job=("job-1", "home-1")
        )


def test_slow_photo_cleanup_does_not_hold_the_completed_poll(authenticated_client, monkeypatch):
    """A slow S3 cleanup must not push the poll past the app's 15 s limit (#486 review)."""
    release = threading.Event()
    started = threading.Event()

    def slow_cleanup(*args, **kwargs):
        started.set()
        release.wait(5)

    summary = {
        "job_id": "job-1",
        "graph": "meal_record",
        "status": "completed",
        "version": 1,
        "pending_input": None,
        "result_status": "approved",
        "result": None,
    }
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "photos")
    monkeypatch.setattr(jobs, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(jobs, "read_mysql_job_summary", Mock(return_value=summary))
    monkeypatch.setattr(jobs, "cleanup_meal_photos", slow_cleanup)
    monkeypatch.setattr(jobs, "IMMEDIATE_PLATE_CLEANUP_WAIT_SECONDS", 0.05)

    began = time.monotonic()
    response = authenticated_client.get("/v1/households/home-1/jobs/job-1")
    elapsed = time.monotonic() - began
    release.set()

    assert started.is_set()
    assert response.status_code == 200
    assert response.json()["status"] == "completed"
    assert elapsed < 2
