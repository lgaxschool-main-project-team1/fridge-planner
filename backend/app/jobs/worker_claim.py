import json
from contextlib import closing
from dataclasses import dataclass
from typing import Any

from pymysql.connections import Connection

from app.jobs.writer import WorkerClaim, claim_queued_job

_SELECT_QUEUED_JOB = """
SELECT household_id, graph, version, request_payload
FROM agent_job
WHERE id = %s AND status = 'queued'
"""


@dataclass(frozen=True)
class ClaimedJob:
    job_id: str
    household_id: str
    graph: str
    version: int
    request_payload: dict[str, Any]
    pending_type: str | None = None


def take_queued_job(
    connection: Connection, job_id: str, *, claim: WorkerClaim | None = None
) -> ClaimedJob | None:
    """Load the job and claim it before handing it to the graph."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(_SELECT_QUEUED_JOB, (job_id,))
        row = cursor.fetchone()

    if row is None:
        return None

    household_id, graph, version, raw_payload = row
    payload = {} if raw_payload is None else json.loads(raw_payload)
    if not isinstance(payload, dict):
        raise ValueError("Job request payload must be a JSON object")

    if not claim_queued_job(
        connection,
        job_id=job_id,
        household_id=household_id,
        expected_version=version,
        claim=claim,
    ):
        return None

    return ClaimedJob(
        job_id=job_id,
        household_id=household_id,
        graph=graph,
        version=version + 1,
        request_payload=payload,
    )
