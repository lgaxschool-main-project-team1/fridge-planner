from contextlib import contextmanager
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import jobs
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.api.request_context import RequestIDFilter
from app.jobs.creation import IdempotencyConflict

HOUSEHOLD_ID = str(uuid4())
JOB_ID = str(uuid4())
URL = f"/v1/households/{HOUSEHOLD_ID}/dinner-plans"


@pytest.mark.parametrize(
    ("created", "publish_fails", "conflict"),
    [(True, False, False), (False, False, False), (True, True, False), (False, False, True)],
)
def test_start_dispatches_only_a_committed_new_job(monkeypatch, created, publish_fails, conflict):
    order = []
    connection = object()

    @contextmanager
    def open_connection():
        yield connection
        order.append("closed")

    def publish(job_id):
        assert job_id == JOB_ID
        order.append("published")
        if publish_fails:
            raise OSError("broker unavailable")

    user = AuthenticatedUser(str(uuid4()), frozenset({HOUSEHOLD_ID}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", open_connection)
    persist = Mock(
        return_value=(JOB_ID, created),
        side_effect=IdempotencyConflict if conflict else None,
    )
    monkeypatch.setattr(jobs, "create_job_once", persist)
    monkeypatch.setattr(jobs, "publish_job", publish)

    key = uuid4()
    with TestClient(app) as client:
        response = client.post(
            URL, json={"meal_date": "2026-12-01"}, headers={"Idempotency-Key": str(key)}
        )

    persist.assert_called_once()
    if conflict:
        assert response.status_code == 409
        error = response.json()["error"]
        assert error["code"] == "IDEMPOTENCY_CONFLICT"
        assert error["request_id"] == response.headers["X-Request-ID"]
        assert order == []
        return

    assert response.status_code == 202
    assert response.json() == {"job_id": JOB_ID, "status": "queued"}
    assert order == (["closed", "published"] if created else ["closed"])


def test_start_store_failure_correlates_response_and_log(monkeypatch, caplog):
    user = AuthenticatedUser(str(uuid4()), frozenset({HOUSEHOLD_ID}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", Mock(side_effect=OSError("db unavailable")))
    caplog.handler.addFilter(RequestIDFilter())

    with TestClient(app) as client:
        response = client.post(
            URL, json={"meal_date": "2026-12-01"}, headers={"Idempotency-Key": str(uuid4())}
        )

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "JOB_STORE_UNAVAILABLE"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert any(
        record.getMessage() == "job store unavailable" and record.request_id == error["request_id"]
        for record in caplog.records
    )


@pytest.mark.parametrize(
    ("access", "body", "key", "status", "code"),
    [
        ("anonymous", {}, None, 422, "VALIDATION_ERROR"),
        ("anonymous", {"meal_date": "2026-12-01"}, None, 401, "UNAUTHENTICATED"),
        ("outside", {"meal_date": "2026-12-01"}, None, 404, "HOUSEHOLD_NOT_FOUND"),
        ("member", {"meal_date": "2026-12-01"}, None, 422, "INVALID_IDEMPOTENCY_KEY"),
        ("member", {"meal_date": "2026-12-01"}, "invalid", 422, "INVALID_IDEMPOTENCY_KEY"),
        ("member", {"meal_date": "2026-12-01"}, JOB_ID, 503, "JOB_STORE_UNAVAILABLE"),
    ],
)
def test_start_common_errors(monkeypatch, access, body, key, status, code):
    user = None
    if access != "anonymous":
        households = frozenset({HOUSEHOLD_ID}) if access == "member" else frozenset()
        user = AuthenticatedUser(str(uuid4()), households)
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.delenv("ONEEAT_JOB_READER", raising=False)
    open_mysql = Mock()
    monkeypatch.setattr(jobs, "open_mysql", open_mysql)

    with TestClient(app) as client:
        response = client.post(
            URL, json=body, headers={} if key is None else {"Idempotency-Key": key}
        )

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    if status == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    open_mysql.assert_not_called()


@pytest.mark.parametrize(
    ("role", "skip", "status"),
    [("member", True, 403), ("member", False, 202), ("parent", True, 202)],
)
def test_skip_challenge_is_parent_only_and_false_preserves_payload(monkeypatch, role, skip, status):
    from contextlib import nullcontext

    from app.auth.membership_reader import HouseholdMembership

    user = AuthenticatedUser(
        str(uuid4()), frozenset({HOUSEHOLD_ID}), (HouseholdMembership(HOUSEHOLD_ID, role),)
    )
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(jobs, "open_mysql", nullcontext)
    persist = Mock(return_value=(JOB_ID, False))
    monkeypatch.setattr(jobs, "create_job_once", persist)

    with TestClient(app) as client:
        response = client.post(
            URL,
            headers={"Idempotency-Key": str(uuid4())},
            json={"meal_date": "2026-12-03", "skip_challenge_today": skip},
        )

    assert response.status_code == status
    if status == 403:
        persist.assert_not_called()
    else:
        expected = {"meal_date": "2026-12-03"}
        if skip:
            expected["skip_challenge_today"] = True
        assert persist.call_args.kwargs["request_payload"] == expected
