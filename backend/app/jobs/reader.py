import json
from contextlib import closing
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from app.graphs.runner import JobRecord
from app.jobs.status import JobSummary, job_to_api_summary, ledger_statuses, to_api_status

_SELECT_JOB_SUMMARY = """
SELECT id, graph, status, version, pending_type, pending_payload, result_status, result
FROM agent_job
WHERE id = %s AND household_id = %s
"""


def _json_object(value: Any) -> dict[str, Any] | None:
    """PyMySQL returns JSON columns as text; tests and other drivers may give dicts."""
    if value is None:
        return None
    if isinstance(value, (str, bytes, bytearray)):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise ValueError("JSON column must hold an object")
    return value


def is_job_id(value: str) -> bool:
    """True for a hyphenated 36-character UUID in any letter case.

    state.md section 4 says job IDs are UUID v4. Only the shape is checked here,
    not the version digit, and case is not restricted. The value is compared with
    the stored ID exactly as given (the column is ascii_bin). Anything that is not
    UUID-shaped is rejected before it reaches SQL.
    """
    try:
        return str(UUID(value)) == value.lower()
    except ValueError:
        return False


def _schedule_cleanup_result(cursor, household_id: str, result: dict[str, Any]) -> dict[str, Any]:
    if result.get("cleanup_status") != "queued":
        return result
    pending = result.get("cleanup_pending_image_ids")
    if not isinstance(pending, list):
        return result

    image_ids = []
    for image_id in pending:
        if isinstance(image_id, str):
            try:
                image_ids.append(str(UUID(image_id)))
            except ValueError:
                continue

    if image_ids:
        cursor.execute(
            """
            SELECT 1 FROM household_image
            WHERE household_id=%s AND image_type='meal_schedule'
              AND id IN %s AND status <> 'deleted'
            LIMIT 1
            """,
            (household_id, tuple(image_ids)),
        )
        if cursor.fetchone() is not None:
            return result
    return {**result, "cleanup_status": "completed", "cleanup_pending_image_ids": []}


def read_mysql_job_summary(
    connection,
    job_id: str,
    authorized_household_id: str,
) -> JobSummary | None:
    if not is_job_id(job_id):
        # Never send a malformed ID to the ascii_bin column.
        return None

    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_JOB_SUMMARY, (job_id, authorized_household_id))
        row = cursor.fetchone()

        if row is None:
            return None
        stored_job_id, graph, status, version, pending_type, pending_payload, result_status, raw = (
            row
        )
        result = _json_object(raw)
        if graph == "school_meal" and status == "done" and result is not None:
            result = _schedule_cleanup_result(cursor, authorized_household_id, result)
    pending = None
    if pending_type is not None:
        # Same shape as the in-memory ledger, so one conversion serves both stores.
        pending = {**(_json_object(pending_payload) or {}), "kind": pending_type}

    job = JobRecord(
        job_id=stored_job_id,
        household_id=authorized_household_id,
        graph=graph,
        status=status,
        version=version,
        pending=pending,
        result_status=result_status,
        result=result,
    )
    return job_to_api_summary(job)


def list_mysql_jobs(
    connection,
    household_id: str,
    *,
    graph: str | None,
    status: str | None,
    before: tuple[datetime, str] | None,
    limit: int,
    include_monthly_reports: bool = True,
) -> list[JobSummary]:
    filters = ["household_id = %s"]
    params: list[Any] = [household_id]
    if not include_monthly_reports:
        # Parent-only jobs (monthly report, stock scan) stay out of member lists.
        filters.append("graph NOT IN ('monthly_report', 'stock_scan', 'stock_video')")
    if graph is not None:
        filters.append("graph = %s")
        params.append(graph)
    if status is not None:
        states = ledger_statuses(status)
        filters.append("status IN %s")
        params.append(states)
    if before is not None:
        created_at, job_id = before
        filters.append("(created_at < %s OR (created_at = %s AND id < %s))")
        params.extend((created_at, created_at, job_id))
    params.append(limit)
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT id, graph, status, version, result_status, created_at, updated_at "
            "FROM agent_job WHERE "
            + " AND ".join(filters)
            + " ORDER BY created_at DESC, id DESC LIMIT %s",
            params,
        )
        rows = cursor.fetchall()
        return [
            {
                "job_id": job_id,
                "graph": graph_name,
                "status": to_api_status(state),
                "version": version,
                "result_status": result_status,
                "created_at": created_at.replace(tzinfo=timezone.utc),
                "updated_at": updated_at.replace(tzinfo=timezone.utc),
            }
            for job_id, graph_name, state, version, result_status, created_at, updated_at in rows
        ]
