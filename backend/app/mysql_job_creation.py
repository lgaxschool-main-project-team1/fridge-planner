import json
from contextlib import closing
from hashlib import sha256
from typing import Any
from uuid import UUID

from pymysql.connections import Connection

from .graphs.state import GraphName
from .mysql_job_writer import create_queued_job

_RESERVE_KEY = """
INSERT INTO idempotency_record (
    user_id, household_id, request_path, request_key, request_hash, created_at
)
VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE request_key = request_key
"""

_READ_RECORD = """
SELECT request_hash, result
FROM idempotency_record
WHERE user_id = %s AND household_id = %s AND request_path = %s AND request_key = %s
FOR UPDATE
"""

_SAVE_REQUEST = """
UPDATE agent_job
SET request_payload = %s
WHERE id = %s AND household_id = %s
"""

_SAVE_RESULT = """
UPDATE idempotency_record
SET result = %s
WHERE user_id = %s AND household_id = %s AND request_path = %s AND request_key = %s
"""


class IdempotencyConflict(Exception):
    """The same request key was already used for different input."""


def create_job_once(
    connection: Connection,
    *,
    household_id: str,
    created_by: str,
    request_path: str,
    idempotency_key: UUID,
    graph: GraphName,
    request_payload: dict[str, Any] | None = None,
) -> str:
    """Create or replay a job using a connection dedicated to this transaction."""
    key_scope = (created_by, household_id, request_path, str(idempotency_key))
    payload_json = json.dumps(
        request_payload if request_payload is not None else {},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    if request_payload:
        hash_input = f"{graph}\n{payload_json}"
    else:
        # Keep previously recorded graph-only requests replayable.
        hash_input = graph
    request_hash = sha256(hash_input.encode("utf-8")).digest()

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(_RESERVE_KEY, (*key_scope, request_hash))
            cursor.execute(_READ_RECORD, key_scope)
            stored_hash, stored_result = cursor.fetchone()

            if stored_hash != request_hash:
                raise IdempotencyConflict("Request key was used for different input")

            if stored_result is None:
                job_id = create_queued_job(
                    connection,
                    household_id=household_id,
                    created_by=created_by,
                    graph=graph,
                )
                cursor.execute(_SAVE_REQUEST, (payload_json, job_id, household_id))
                cursor.execute(_SAVE_RESULT, (json.dumps({"job_id": job_id}), *key_scope))
            else:
                job_id = json.loads(stored_result)["job_id"]

        connection.commit()
        return job_id
    except Exception:
        connection.rollback()
        raise
