import json
from contextlib import closing
from typing import Any, Literal

from pymysql.connections import Connection

from app.jobs.worker_claim import ClaimedJob

_SAVE_OUTCOME = """
UPDATE agent_job
SET status = %s,
    version = version + 1,
    stage = %s,
    pending_type = %s,
    pending_payload = %s,
    accepted_input = NULL,
    accepted_version = NULL,
    claimed_by = NULL,
    claimed_task_id = NULL,
    claimed_at = NULL,
    result_status = %s,
    result = %s,
    error_code = %s,
    updated_at = UTC_TIMESTAMP(6),
    completed_at = CASE WHEN %s = 'waiting' THEN NULL ELSE UTC_TIMESTAMP(6) END
WHERE id = %s AND household_id = %s AND status = 'running' AND version = %s
"""


def service_consent_hold() -> dict[str, Any]:
    return {
        "status": "done",
        "result_status": "held",
        "result": {"status": "held", "reason": "service_consent_required"},
    }


def save_job_outcome(
    connection: Connection,
    job: ClaimedJob,
    *,
    status: Literal["waiting", "done", "failed"],
    stage: str | None = None,
    pending_type: str | None = None,
    pending_payload: dict[str, Any] | None = None,
    result_status: str | None = None,
    result: dict[str, Any] | None = None,
    error_code: str | None = None,
) -> bool:
    """Save the outcome only if this worker still owns the running version."""
    if status not in {"waiting", "done", "failed"}:
        raise ValueError("Unsupported job outcome")
    if status == "waiting":
        if not pending_type or pending_payload is None:
            raise ValueError("Waiting jobs require a pending type and payload")
    elif pending_type is not None or pending_payload is not None:
        raise ValueError("Terminal jobs cannot have pending input")

    if status == "done":
        if not result_status or result is None:
            raise ValueError("Done jobs require a result status and result")
    elif result_status is not None or result is not None:
        raise ValueError("Only done jobs can have a result")

    if status == "failed":
        if not error_code:
            raise ValueError("Failed jobs require an error code")
    elif error_code is not None:
        raise ValueError("Only failed jobs can have an error code")

    params = (
        status,
        stage,
        pending_type,
        (None if pending_payload is None else json.dumps(pending_payload, allow_nan=False)),
        result_status,
        None if result is None else json.dumps(result, allow_nan=False),
        error_code,
        status,
        job.job_id,
        job.household_id,
        job.version,
    )
    with closing(connection.cursor()) as cursor:
        cursor.execute(_SAVE_OUTCOME, params)
        return cursor.rowcount == 1


_FAIL_UNREADABLE = """
UPDATE agent_job
SET status = 'failed',
    version = version + 1,
    pending_type = NULL,
    pending_payload = NULL,
    accepted_input = NULL,
    accepted_version = NULL,
    claimed_by = NULL,
    claimed_task_id = NULL,
    claimed_at = NULL,
    error_code = %s,
    updated_at = UTC_TIMESTAMP(6),
    completed_at = UTC_TIMESTAMP(6)
WHERE id = %s AND status IN ('queued', 'resuming')
"""


def fail_unreadable_job(connection: Connection, job_id: str, error_code: str) -> bool:
    """Fail a queued/resuming job whose stored input cannot be read.

    Without this the dispatcher would publish the same broken job forever.
    """
    with closing(connection.cursor()) as cursor:
        cursor.execute(_FAIL_UNREADABLE, (error_code, job_id))
        return cursor.rowcount == 1
