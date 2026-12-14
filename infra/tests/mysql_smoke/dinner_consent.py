"""Verify Graph A service consent boundaries with the real MySQL ledger."""

from contextlib import closing
from datetime import date
from unittest.mock import Mock, patch
from uuid import uuid4

from celery import Celery
from fastapi.testclient import TestClient

from app.api import job_responses, jobs
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.main import app as api
from app.db.connection import open_mysql
from app.db.households.consents import ConsentChoices, update_household_consents
from app.jobs.execution import run_pending_job
from app.worker.config import JOB_TASK
from app.worker.tasks import register_job_task

household, user_id = (str(uuid4()) for _ in range(2))
route = f"/v1/households/{household}"
meal_date = date.today().isoformat()

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))
    cursor.execute(
        "INSERT INTO household (id, display_name) VALUES (%s, 'Consent smoke')", (household,)
    )
    cursor.execute(
        "INSERT INTO household_membership (household_id, user_id, role) VALUES (%s, %s, 'parent')",
        (household, user_id),
    )


def change_consent(version, service_use):
    with open_mysql() as connection:
        update_household_consents(
            connection,
            household_id=household,
            user_id=user_id,
            expected_version=version,
            choices=ConsentChoices(service_use=service_use),
            policy_version="ci",
        )


def set_waiting(job_id):
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            UPDATE agent_job
            SET status='waiting', version=2, pending_type='approve_plan', pending_payload='{}'
            WHERE id=%s AND status='queued'
            """,
            (job_id,),
        )
        assert cursor.rowcount == 1


def assert_held(job_id):
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT status, result_status, JSON_UNQUOTE(JSON_EXTRACT(result, '$.reason'))
            FROM agent_job WHERE id=%s
            """,
            (job_id,),
        )
        assert cursor.fetchone() == ("done", "held", "service_consent_required")
        cursor.execute("SELECT COUNT(*) FROM dinner_plan WHERE source_job_id=%s", (job_id,))
        assert cursor.fetchone() == (0,)
        cursor.execute(
            "SELECT COUNT(*) FROM agent_job WHERE household_id=%s AND graph='meal_record'",
            (household,),
        )
        assert cursor.fetchone() == (0,)


api.dependency_overrides[get_authenticated_user] = lambda: AuthenticatedUser(
    user_id, frozenset({household})
)
with (
    patch.dict("os.environ", {"ONEEAT_JOB_READER": "mysql"}),
    patch.object(jobs, "publish_job") as start_publish,
    patch.object(job_responses, "publish_job") as resume_publish,
    TestClient(api) as client,
):
    start_key = {"Idempotency-Key": str(uuid4())}

    def start(key):
        return client.post(f"{route}/dinner-plans", headers=key, json={"meal_date": meal_date})

    def respond(job_id, key):
        return client.post(
            f"{route}/jobs/{job_id}/responses",
            headers=key,
            json={"expected_version": 2, "type": "approve_plan", "data": {"approved": True}},
        )

    denied = start(start_key)
    assert denied.status_code == 403, denied.json()
    assert denied.json()["error"]["code"] == "SERVICE_CONSENT_REQUIRED"
    assert denied.headers["Cache-Control"] == "no-store"
    start_publish.assert_not_called()

    change_consent(0, True)
    created = start(start_key)
    assert created.status_code == 202, created.json()
    queued_id = created.json()["job_id"]
    waiting_id = start({"Idempotency-Key": str(uuid4())}).json()["job_id"]
    accepted_id = start({"Idempotency-Key": str(uuid4())}).json()["job_id"]
    assert start_publish.call_count == 3
    set_waiting(waiting_id)
    set_waiting(accepted_id)
    accepted_key = {"Idempotency-Key": str(uuid4())}
    accepted = respond(accepted_id, accepted_key)
    assert accepted.status_code == 202, accepted.json()

    change_consent(1, False)
    assert start(start_key).json() == created.json()
    assert start_publish.call_count == 3
    denied_response = respond(waiting_id, {"Idempotency-Key": str(uuid4())})
    assert denied_response.status_code == 403, denied_response.json()
    assert denied_response.json()["error"]["code"] == "SERVICE_CONSENT_REQUIRED"
    assert denied_response.headers["Cache-Control"] == "no-store"
    assert respond(accepted_id, accepted_key).json() == accepted.json()
    resume_publish.assert_called_once_with(accepted_id)
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute("SELECT status, version FROM agent_job WHERE id=%s", (waiting_id,))
        assert cursor.fetchone() == ("waiting", 2)

    factory = Mock(side_effect=AssertionError("withdrawn job must not build graph tools"))
    worker = Celery("dinner-consent-smoke")
    register_job_task(worker, tools_for_job=factory)
    assert worker.tasks[JOB_TASK](queued_id) == "saved"
    assert_held(queued_id)
    factory.assert_not_called()

    # Simulate withdrawal after the graph has already passed its own check.
    approval = {"status": "approved", "menu": {"name": "시험 메뉴"}}
    assert (
        run_pending_job(
            accepted_id,
            open_connection=open_mysql,
            invoke_graph=lambda *_: {"result": approval},
        )
        == "saved"
    )
    assert_held(accepted_id)

api.dependency_overrides.pop(get_authenticated_user)
print("MySQL dinner consent: withdrawal blocks start/resume and approval; receipts replay.")
