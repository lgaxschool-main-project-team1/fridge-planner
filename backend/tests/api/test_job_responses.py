from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import job_responses
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app
from app.graphs.runner import InvalidAnswer, JobForbidden
from app.jobs.creation import IdempotencyConflict
from app.jobs.resume import ResumeDeadlinePassed, ResumeNotFound, ResumeVersionConflict

HOUSEHOLD = str(uuid4())
JOB = str(uuid4())
USER = str(uuid4())
PATH = f"/v1/households/{HOUSEHOLD}/jobs/{JOB}/responses"
BODY = {"expected_version": 3, "type": "choose_menu", "data": {"candidate_id": "c1"}}
SNAPSHOT = {
    "job_id": JOB,
    "graph": "dinner_plan",
    "status": "running",
    "version": 4,
    "pending_input": None,
    "result_status": None,
    "result": None,
}


@pytest.fixture
def api(monkeypatch):
    user = AuthenticatedUser(USER, frozenset({HOUSEHOLD}))
    monkeypatch.setitem(app.dependency_overrides, get_authenticated_user, lambda: user)
    monkeypatch.setenv("ONEEAT_JOB_READER", "mysql")
    monkeypatch.setattr(job_responses, "open_mysql", nullcontext)
    persist = Mock()
    publish = Mock()
    monkeypatch.setattr(job_responses, "resume_job_once", persist)
    monkeypatch.setattr(job_responses, "publish_job", publish)
    with TestClient(app) as client:
        yield client, persist, publish


@pytest.mark.parametrize("accepted", [True, False])
def test_only_a_newly_accepted_response_is_published(api, accepted):
    client, persist, publish = api
    persist.return_value = SNAPSHOT, accepted
    key = uuid4()

    response = client.post(PATH, json=BODY, headers={"Idempotency-Key": str(key)})

    assert response.status_code == 202
    assert response.json() == SNAPSHOT
    assert response.headers["Cache-Control"] == "no-store"
    args = persist.call_args.kwargs
    assert args["actor_id"] == USER
    assert args["household_id"] == HOUSEHOLD
    assert args["job_id"] == JOB
    assert args["expected_version"] == 3
    assert args["confirmation_type"] == "choose_menu"
    assert args["idempotency_key"] == key
    if accepted:
        publish.assert_called_once_with(JOB)
    else:
        publish.assert_not_called()


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ResumeNotFound, 404, "JOB_NOT_FOUND"),
        (JobForbidden, 403, "FORBIDDEN"),
        (ResumeDeadlinePassed, 409, "DEADLINE_PASSED"),
        (ResumeVersionConflict, 409, "VERSION_CONFLICT"),
        (IdempotencyConflict, 409, "IDEMPOTENCY_CONFLICT"),
        (InvalidAnswer, 422, "INVALID_JOB_RESPONSE"),
        (OSError, 503, "JOB_STORE_UNAVAILABLE"),
    ],
)
def test_response_errors_do_not_publish(api, error, status, code):
    client, persist, publish = api
    persist.side_effect = error

    response = client.post(PATH, json=BODY, headers={"Idempotency-Key": str(uuid4())})

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]
    publish.assert_not_called()


def test_missing_idempotency_key_does_not_write(api):
    client, persist, publish = api

    response = client.post(PATH, json=BODY)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"
    persist.assert_not_called()
    publish.assert_not_called()


def test_dispatch_failure_keeps_committed_response_accepted(api):
    client, persist, publish = api
    persist.return_value = SNAPSHOT, True
    publish.side_effect = OSError("broker unavailable")

    response = client.post(PATH, json=BODY, headers={"Idempotency-Key": str(uuid4())})

    assert response.status_code == 202
    assert response.json() == SNAPSHOT
    publish.assert_called_once_with(JOB)


def test_invalid_expected_version_reports_field_without_echoing_value(api):
    client, persist, publish = api
    response = client.post(
        PATH,
        json={**BODY, "expected_version": "private-input"},
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert response.status_code == 422
    assert {"loc": ["body", "expected_version"], "type": "int_type"} in response.json()["error"][
        "fields"
    ]
    assert "private-input" not in response.text
    persist.assert_not_called()
    publish.assert_not_called()


def test_replayed_snapshot_is_filtered_without_mutating_receipt(api):
    client, persist, publish = api
    stored = {**SNAPSHOT, "result": {"details": {"issues": ["internal"], "reason": "held"}}}
    persist.return_value = stored, False

    response = client.post(PATH, json=BODY, headers={"Idempotency-Key": str(uuid4())})

    assert response.status_code == 202
    assert response.json()["result"] == {"details": {"reason": "held", "issues": []}}
    assert stored["result"]["details"]["issues"] == ["internal"]
    publish.assert_not_called()
