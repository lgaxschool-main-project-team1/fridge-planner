import json
from contextlib import closing
from dataclasses import dataclass
from datetime import timezone
from typing import Any

from pymysql.connections import Connection

from app.jobs.worker_claim import ClaimedJob
from app.jobs.writer import WorkerClaim

_SELECT_RESUMING = """
SELECT household_id, graph, version, request_payload,
       accepted_input, accepted_by, accepted_at, pending_type
FROM agent_job
WHERE id = %s AND status = 'resuming'
"""

_CLAIM_RESUMING = """
UPDATE agent_job
SET status = 'running',
    dispatch_attempt_count = 0,
    version = version + 1,
    updated_at = UTC_TIMESTAMP(6),
    claimed_by = %s, claimed_task_id = %s, claimed_at = IF(%s IS NULL, NULL, UTC_TIMESTAMP(6))
WHERE id = %s AND household_id = %s AND status = 'resuming' AND version = %s
"""


@dataclass(frozen=True)
class ClaimedResume:
    job: ClaimedJob
    response: dict[str, Any]


def _read_object(raw: str) -> dict[str, Any]:
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Stored value must be a JSON object")
    return value


def take_resuming_job(
    connection: Connection, job_id: str, *, claim: WorkerClaim | None = None
) -> ClaimedResume | None:
    """Return the accepted response if this worker wins the claim."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_RESUMING, (job_id,))
        row = cursor.fetchone()
        if row is None:
            return None

        (
            household_id,
            graph,
            version,
            raw_payload,
            raw_input,
            raw_actor,
            accepted_at,
            pending_type,
        ) = row
        if raw_input is None or raw_actor is None or accepted_at is None:
            raise ValueError("Resuming job is missing its accepted response")

        payload = {} if raw_payload is None else _read_object(raw_payload)
        response = {
            **_read_object(raw_input),
            "confirmed_by": _read_object(raw_actor),
            "confirmed_at": accepted_at.replace(tzinfo=timezone.utc).isoformat(),
        }
        cursor.execute(
            _CLAIM_RESUMING,
            (
                claim.hostname if claim else None,
                claim.task_id if claim else None,
                claim.task_id if claim else None,
                job_id,
                household_id,
                version,
            ),
        )
        if cursor.rowcount != 1:
            return None

    return ClaimedResume(
        job=ClaimedJob(
            job_id=job_id,
            household_id=household_id,
            graph=graph,
            version=version + 1,
            request_payload=payload,
            pending_type=pending_type,
        ),
        response=response,
    )
