import json
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from typing import Any
from uuid import UUID

from pymysql.connections import Connection

from app.db.idempotency import claim_request_key, save_request_result
from app.graphs.state import GraphName
from app.jobs.writer import create_queued_job

_SAVE_REQUEST = """
UPDATE agent_job
SET request_payload = %s
WHERE id = %s AND household_id = %s
"""


class IdempotencyConflict(Exception):
    """The same request key was already used for different input."""


def _encode_payload(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def create_job_once(
    connection: Connection,
    *,
    household_id: str,
    created_by: str,
    request_path: str,
    idempotency_key: UUID,
    graph: GraphName,
    request_payload: dict[str, Any] | None = None,
    prepare_new_job: Callable[[Connection], dict[str, Any]] | None = None,
    reuse_active_job: Callable[[Connection, str], str | None] | None = None,
) -> tuple[str, bool]:
    """Fingerprint the client input and prepare the worker payload only for new jobs."""
    key_scope = (created_by, household_id, request_path, str(idempotency_key))
    payload_json = _encode_payload(request_payload or {})
    request_hash = sha256(f"{graph}\n{payload_json}".encode("utf-8")).digest()

    created = False
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            stored_hash, stored_result = claim_request_key(cursor, key_scope, request_hash)

            if stored_hash != request_hash:
                raise IdempotencyConflict("Request key was used for different input")

            if stored_result is None:
                if prepare_new_job is not None:
                    payload_json = _encode_payload(prepare_new_job(connection))
                job_id = reuse_active_job(connection, payload_json) if reuse_active_job else None
                if job_id is None:
                    job_id = create_queued_job(
                        connection,
                        household_id=household_id,
                        created_by=created_by,
                        graph=graph,
                    )
                    cursor.execute(_SAVE_REQUEST, (payload_json, job_id, household_id))
                    created = True
                save_request_result(cursor, key_scope, {"job_id": job_id})
            else:
                job_id = json.loads(stored_result)["job_id"]

        connection.commit()
        return job_id, created
    except Exception:
        connection.rollback()
        raise
