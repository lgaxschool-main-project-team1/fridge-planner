"""Persist the final graph A approval and its initial child jobs together."""

import json
from contextlib import closing
from datetime import date
from typing import Any
from uuid import uuid4

from pymysql.connections import Connection

from app.db.households.consents import ServiceConsentRequired, require_service_consent
from app.db.label_declarations import read_profile_version
from app.db.shopping import insert_plan_items
from app.jobs.meal_checks import insert_waiting_meal_job, meal_deadline
from app.jobs.outcome import save_job_outcome, service_consent_hold
from app.jobs.worker_claim import ClaimedJob


def save_dinner_approval(connection: Connection, job: ClaimedJob, outcome: dict[str, Any]) -> bool:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT accepted_by, accepted_at FROM agent_job
            WHERE id=%s AND household_id=%s AND status='running' AND version=%s
            FOR UPDATE
            """,
            (job.job_id, job.household_id, job.version),
        )
        row = cursor.fetchone()
        if row is None:
            return False

        actor = json.loads(row[0]) if row[0] else {}
        approved_at = row[1]
        result = dict(outcome["result"])
        profile_version = result.pop("_profile_version", None)
        menu = result.get("menu")
        name = menu.get("name") if isinstance(menu, dict) else None
        if (
            not isinstance(name, str)
            or not name.strip()
            or actor.get("role") != "parent"
            or not actor.get("id")
            or approved_at is None
            or (result["status"] == "substitute" and result.get("accepted") is not True)
        ):
            return save_job_outcome(
                connection, job, status="failed", error_code="INVALID_DINNER_APPROVAL"
            )

        try:
            require_service_consent(cursor, job.household_id, lock=True)
        except ServiceConsentRequired:
            return save_job_outcome(connection, job, **service_consent_hold())

        if profile_version is not None and profile_version != read_profile_version(
            cursor, job.household_id
        ):
            return save_job_outcome(
                connection,
                job,
                status="done",
                stage=outcome.get("stage"),
                result_status="held",
                result={"status": "held", "reason": "validation_failed"},
            )

        meal_date = date.fromisoformat(job.request_payload["meal_date"])
        plan_id = str(uuid4())
        plan = {**result, "plan_id": plan_id, "version": 1}
        cursor.execute(
            """
            INSERT INTO dinner_plan
              (id, source_job_id, household_id, meal_date, version,
               approved_by, approved_at, result)
            VALUES (%s, %s, %s, %s, 1, %s, %s, %s)
            """,
            (
                plan_id,
                job.job_id,
                job.household_id,
                meal_date,
                actor["id"],
                approved_at,
                json.dumps(plan, allow_nan=False),
            ),
        )
        insert_plan_items(cursor, household_id=job.household_id, plan_id=plan_id, result=result)
        cursor.execute(
            "SELECT profile FROM household_profile WHERE household_id=%s",
            (job.household_id,),
        )
        profile = cursor.fetchone()
        members = json.loads(profile[0])["members"] if profile else []
        child_ids = sorted({member["member_id"] for member in members if member["kind"] == "child"})
        deadline = meal_deadline(meal_date)
        child_jobs = []
        for child_id in child_ids:
            child_job = insert_waiting_meal_job(
                cursor,
                household_id=job.household_id,
                actor_id=actor["id"],
                child_id=child_id,
                meal_date=meal_date,
                plan=plan,
                deadline=deadline,
            )
            child_jobs.append({"child_id": child_id, "job_id": child_job})
            cursor.execute(
                "INSERT INTO dinner_plan_child_job (plan_id, child_id, job_id) VALUES (%s, %s, %s)",
                (plan_id, child_id, child_job),
            )

    return save_job_outcome(
        connection, job, **{**outcome, "result": {**plan, "meal_record_jobs": child_jobs}}
    )
