"""Open a new B1 for a late correction while retaining the original job."""

import json
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from pymysql.connections import Connection

from app.db.dinner_plans import InvalidDinnerPlanData
from app.db.idempotency import claim_request_key, save_request_result
from app.db.meal_records import require_meal_record_child
from app.jobs.creation import IdempotencyConflict

_KST = timezone(timedelta(hours=9))


class MealCheckNotFound(Exception):
    """The plan or the original child job is outside the accessible scope."""


class MealCheckForbidden(Exception):
    """Only an active parent can open a correction."""


class MealCheckConflict(Exception):
    """A job is still active or the latest record belongs to a different plan."""


def meal_deadline(day: date) -> datetime:
    return (
        datetime.combine(day + timedelta(days=1), time(12), _KST)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


def insert_waiting_meal_job(
    cursor,
    *,
    household_id: str,
    actor_id: str,
    child_id: str,
    meal_date: date,
    plan: dict[str, Any],
    deadline: datetime,
    correction: bool = False,
) -> str:
    job_id = str(uuid4())
    pending = {
        "menu": {"name": plan["menu"]["name"]},
        "child_id": child_id,
        "plan_id": plan["plan_id"],
    }
    request = {"plan": plan, "child_id": child_id, "meal_date": meal_date.isoformat()}
    if correction:
        request["correction"] = True
    cursor.execute(
        """
        INSERT INTO agent_job
          (id, household_id, created_by, graph, status, stage, pending_type,
           pending_payload, deadline_at, request_payload, created_at, updated_at)
        VALUES (%s, %s, %s, 'meal_record', 'waiting', 'start', 'confirm_meal',
                %s, %s, %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
        """,
        (
            job_id,
            household_id,
            actor_id,
            json.dumps(pending),
            deadline,
            json.dumps(request, allow_nan=False),
        ),
    )
    return job_id


def open_meal_check(
    connection: Connection,
    *,
    household_id: str,
    actor_id: str,
    plan_id: str,
    child_id: str,
    idempotency_key: UUID,
    now: datetime,
) -> str:
    scope = (
        actor_id,
        household_id,
        f"/v1/households/{{hid}}/dinner-plans/{plan_id}/meal-check",
        str(idempotency_key),
    )
    fingerprint = sha256(child_id.encode("ascii")).digest()
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            # Serialize corrections across the household, including two plans for one day.
            cursor.execute("SELECT id FROM household WHERE id=%s FOR UPDATE", (household_id,))
            if cursor.fetchone() is None:
                raise MealCheckNotFound
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id=%s AND user_id=%s AND revoked_at IS NULL FOR SHARE
                """,
                (household_id, actor_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise MealCheckNotFound
            if membership[0] != "parent":
                raise MealCheckForbidden

            stored_hash, stored_result = claim_request_key(cursor, scope, fingerprint)
            if stored_hash != fingerprint:
                raise IdempotencyConflict
            if stored_result is None:
                require_meal_record_child(connection, household_id, child_id)
                job_id = _replace_child_job(cursor, household_id, actor_id, plan_id, child_id, now)
                save_request_result(cursor, scope, {"job_id": job_id})
            else:
                job_id = json.loads(stored_result)["job_id"]
        connection.commit()
        return job_id
    except Exception:
        connection.rollback()
        raise


def _replace_child_job(cursor, household_id, actor_id, plan_id, child_id, now) -> str:
    cursor.execute(
        """
        SELECT p.meal_date, p.result, j.status
        FROM dinner_plan AS p
        JOIN dinner_plan_child_job AS c ON c.plan_id=p.id AND c.child_id=%s
        JOIN agent_job AS j ON j.id=c.job_id AND j.household_id=p.household_id
        WHERE p.id=%s AND p.household_id=%s AND j.graph='meal_record'
        FOR UPDATE
        """,
        (child_id, plan_id, household_id),
    )
    row = cursor.fetchone()
    if row is None:
        raise MealCheckNotFound
    meal_date, raw_plan, status = row
    if status not in {"done", "expired", "failed"}:
        raise MealCheckConflict

    cursor.execute(
        """
        SELECT 1
        FROM dinner_plan AS p
        JOIN dinner_plan_child_job AS c ON c.plan_id=p.id AND c.child_id=%s
        JOIN agent_job AS j ON j.id=c.job_id AND j.household_id=p.household_id
        WHERE p.household_id=%s AND p.meal_date=%s AND p.id<>%s AND j.graph='meal_record'
          AND j.status IN ('waiting', 'queued', 'resuming', 'running')
        LIMIT 1 FOR UPDATE
        """,
        (child_id, household_id, meal_date, plan_id),
    )
    if cursor.fetchone() is not None:
        raise MealCheckConflict
    cursor.execute(
        """
        SELECT JSON_UNQUOTE(JSON_EXTRACT(record, '$.plan_id')) FROM meal_record
        WHERE household_id=%s AND child_id=%s AND meal_date=%s FOR UPDATE
        """,
        (household_id, child_id, meal_date),
    )
    current_record = cursor.fetchone()
    if current_record is not None and current_record[0] not in (None, plan_id):
        raise MealCheckConflict

    plan = json.loads(raw_plan)
    menu = plan.get("menu") if isinstance(plan, dict) else None
    if not isinstance(menu, dict) or not isinstance(menu.get("name"), str) or not menu["name"]:
        raise InvalidDinnerPlanData("Correction plan is missing its menu")
    job_id = insert_waiting_meal_job(
        cursor,
        household_id=household_id,
        actor_id=actor_id,
        child_id=child_id,
        meal_date=meal_date,
        plan={**plan, "plan_id": plan_id},
        deadline=meal_deadline(now.astimezone(_KST).date()),
        correction=True,
    )
    cursor.execute(
        "UPDATE dinner_plan_child_job SET job_id=%s WHERE plan_id=%s AND child_id=%s",
        (job_id, plan_id, child_id),
    )
    return job_id
