import json
from contextlib import closing
from typing import Any
from uuid import UUID

from app.graphs.runner import JobRecord
from app.jobs.status import JobSummary, job_to_api_summary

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

    stored_job_id, graph, status, version, pending_type, pending_payload, result_status, result = (
        row
    )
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
        result=_json_object(result),
    )
    return job_to_api_summary(job)
