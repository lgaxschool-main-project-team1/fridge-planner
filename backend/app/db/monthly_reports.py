"""Link one graph-D job to each household/child/month and read completed outputs."""

import json
from contextlib import closing
from datetime import date, timezone

from pymysql.connections import Connection

from app.db.households.profiles import read_recommendation_child_ids
from app.jobs.writer import create_queued_job


class ReportChildNotFound(Exception):
    """The child is outside the household's current profile."""


def start_monthly_report(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    child_id: str,
    month: date,
    as_of: date | None,
) -> tuple[str, bool]:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            # Serialize report creation for the household so different parents reuse one job.
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            if cursor.fetchone() is None or child_id not in read_recommendation_child_ids(
                connection, household_id=household_id
            ):
                raise ReportChildNotFound
            cursor.execute(
                "SELECT job_id FROM monthly_report_job "
                "WHERE household_id = %s AND child_id = %s AND report_month = %s",
                (household_id, child_id, month),
            )
            existing = cursor.fetchone()
            if existing is not None:
                connection.commit()
                return existing[0], False

            job_id = create_queued_job(
                connection, household_id=household_id, created_by=user_id, graph="monthly_report"
            )
            payload = {"child_id": child_id, "month": month.strftime("%Y-%m")}
            if as_of is not None:
                payload["as_of"] = as_of.isoformat()
            cursor.execute(
                "UPDATE agent_job SET request_payload = %s WHERE id = %s",
                (json.dumps(payload), job_id),
            )
            cursor.execute(
                "INSERT INTO monthly_report_job (household_id, child_id, report_month, job_id) "
                "VALUES (%s, %s, %s, %s)",
                (household_id, child_id, month, job_id),
            )
        connection.commit()
        return job_id, True
    except Exception:
        connection.rollback()
        raise


def read_monthly_reports(
    connection: Connection,
    *,
    household_id: str,
    report_id: str | None = None,
    before: tuple[date, str] | None = None,
    limit: int = 21,
) -> list[dict]:
    filters = ["r.household_id = %s", "j.status = 'done'", "j.result_status = 'approved'"]
    params = [household_id]
    columns = "r.job_id, r.child_id, r.report_month, j.completed_at"
    if report_id is not None:
        filters.append("r.job_id = %s")
        params.append(report_id)
        columns += ", j.result"
    if before is not None:
        filters.append("(r.report_month < %s OR (r.report_month = %s AND r.job_id < %s))")
        params.extend((before[0], before[0], before[1]))
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {columns} FROM monthly_report_job r JOIN agent_job j ON j.id = r.job_id "
            "WHERE "
            + " AND ".join(filters)
            + " ORDER BY r.report_month DESC, r.job_id DESC LIMIT %s",
            (*params, limit),
        )
        rows = cursor.fetchall()
    items = []
    for row in rows:
        job_id, child_id, month, completed_at, *result = row
        item = {
            "report_id": job_id,
            "child_id": child_id,
            "month": month.strftime("%Y-%m"),
            "generated_at": completed_at.replace(tzinfo=timezone.utc),
            "data_source": "mock",
        }
        if result:
            outcome = json.loads(result[0])
            if not isinstance(outcome, dict) or outcome.get("data_source") != "mock":
                raise ValueError("Invalid stored demo report")
            item["report"] = outcome
        items.append(item)
    return items
