"""Household-scoped reads from the approved dinner plan ledger."""

import json
from contextlib import closing
from datetime import date, datetime, timezone
from typing import Any

from pymysql.connections import Connection

_COLUMNS = "id, meal_date, version, approved_by, approved_at, result"


class InvalidDinnerPlanData(ValueError):
    """The persisted plan cannot be decoded."""


def _decode_plan(row: tuple) -> dict[str, Any]:
    plan_id, meal_date, version, approved_by, approved_at, result = row
    try:
        payload = json.loads(result)
    except (ValueError, TypeError, RecursionError) as error:
        raise InvalidDinnerPlanData("Invalid stored plan JSON") from error
    if not isinstance(payload, dict) or not isinstance(approved_at, datetime):
        raise InvalidDinnerPlanData("Invalid stored plan fields")
    return {
        **payload,
        "plan_id": plan_id,
        "meal_date": meal_date,
        "version": version,
        "approved_by": approved_by,
        "approved_at": approved_at.replace(tzinfo=timezone.utc),
    }


def list_dinner_plans(
    connection: Connection,
    household_id: str,
    *,
    start_date: date | None,
    end_date: date | None,
    before: tuple[date, str] | None,
    limit: int,
) -> list[dict[str, Any]]:
    filters = ["household_id = %s"]
    params: list[Any] = [household_id]
    if start_date is not None:
        filters.append("meal_date >= %s")
        params.append(start_date)
    if end_date is not None:
        filters.append("meal_date <= %s")
        params.append(end_date)
    if before is not None:
        day, plan_id = before
        filters.append("(meal_date < %s OR (meal_date = %s AND id < %s))")
        params.extend((day, day, plan_id))
    params.append(limit)
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM dinner_plan WHERE "
            + " AND ".join(filters)
            + " ORDER BY meal_date DESC, id DESC LIMIT %s",
            params,
        )
        return [_decode_plan(row) for row in cursor.fetchall()]


def read_dinner_plan(
    connection: Connection, household_id: str, plan_id: str
) -> dict[str, Any] | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM dinner_plan WHERE household_id=%s AND id=%s",
            (household_id, plan_id),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        cursor.execute(
            "SELECT child_id, job_id FROM dinner_plan_child_job WHERE plan_id=%s ORDER BY child_id",
            (plan_id,),
        )
        jobs = [{"child_id": child_id, "job_id": job_id} for child_id, job_id in cursor.fetchall()]
    return {**_decode_plan(row), "meal_record_jobs": jobs}
