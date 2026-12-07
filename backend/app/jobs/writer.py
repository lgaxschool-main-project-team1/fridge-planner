from contextlib import closing
from dataclasses import dataclass
from uuid import uuid4

from pymysql.connections import Connection

from app.graphs.state import GraphName


@dataclass(frozen=True)
class WorkerClaim:
    hostname: str
    task_id: str


_INSERT_JOB = """
INSERT INTO agent_job (
    id, household_id, created_by, graph, status, version, schema_version,
    created_at, updated_at
)
VALUES (%s, %s, %s, %s, 'queued', 1, 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
"""

_CLAIM_QUEUED_JOB = """
UPDATE agent_job
SET status = 'running', version = version + 1, updated_at = UTC_TIMESTAMP(6),
    dispatch_attempt_count = 0,
    claimed_by = %s, claimed_task_id = %s, claimed_at = IF(%s IS NULL, NULL, UTC_TIMESTAMP(6))
WHERE id = %s AND household_id = %s AND status = 'queued' AND version = %s
"""


def create_queued_job(
    connection: Connection,
    *,
    household_id: str,
    created_by: str,
    graph: GraphName,
) -> str:
    """Insert a queued job and return its ID for use as the graph thread ID."""
    job_id = str(uuid4())
    with closing(connection.cursor()) as cursor:
        cursor.execute(_INSERT_JOB, (job_id, household_id, created_by, graph))
    return job_id


def claim_queued_job(
    connection: Connection,
    *,
    job_id: str,
    household_id: str,
    expected_version: int,
    claim: WorkerClaim | None = None,
) -> bool:
    """Return whether this caller moved the expected job to running."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            _CLAIM_QUEUED_JOB,
            (
                claim.hostname if claim else None,
                claim.task_id if claim else None,
                claim.task_id if claim else None,
                job_id,
                household_id,
                expected_version,
            ),
        )
        return cursor.rowcount == 1
