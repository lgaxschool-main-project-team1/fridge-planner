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


def read_recent_confirmed_menu_ids(
    connection: Connection, household_id: str, child_ids: list[str], start: date, before: date
) -> list[str]:
    """Return one entry per prior plan confirmed eaten by any registered child."""
    if not child_ids:
        return []
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT JSON_EXTRACT(p.result, '$.menu.menu_id')
            FROM dinner_plan AS p
            WHERE p.household_id = %s AND p.meal_date >= %s AND p.meal_date < %s
              AND EXISTS (
                  SELECT 1 FROM meal_record AS m
                  WHERE m.household_id = p.household_id AND m.meal_date = p.meal_date
                    AND m.child_id IN %s
                    AND JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.plan_id')) = p.id
                    AND JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.status')) = 'confirmed'
              )
            ORDER BY p.meal_date DESC, p.approved_at DESC, p.id DESC
            """,
            (household_id, start, before, tuple(child_ids)),
        )
        rows = cursor.fetchall()
    menu_ids = []
    for (raw_menu_id,) in rows:
        menu_id = json.loads(raw_menu_id) if raw_menu_id is not None else None
        if isinstance(menu_id, str) and menu_id.strip():
            menu_ids.append(menu_id)
    return menu_ids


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
