import json
from contextlib import closing
from datetime import datetime, timezone
from typing import Any

from pymysql.connections import Connection

_ACCEPT_RESUME = """
UPDATE agent_job
SET status = 'resuming',
    next_dispatch_at = NULL,
    version = version + 1,
    accepted_input = %s,
    accepted_version = %s,
    accepted_by = %s,
    accepted_at = %s,
    updated_at = UTC_TIMESTAMP(6)
WHERE id = %s
  AND household_id = %s
  AND status = 'waiting'
  AND pending_type = %s
  AND version = %s
  AND (deadline_at IS NULL OR deadline_at > %s)
"""


def accept_job_response(
    connection: Connection,
    *,
    job_id: str,
    household_id: str,
    pending_type: str,
    expected_version: int,
    response_data: dict[str, Any],
    actor_id: str,
    actor_role: str,
    request_time: datetime,
) -> bool:
    """Accept a validated response against the expected waiting version.

    The caller (the resume API) must validate ``response_data`` first with R2's
    answer validation for ``{"kind": pending_type, **pending_payload}``: allowed
    role, offered choices only, and no client-sent ``confirmed_by``/``confirmed_at``.
    The server adds the confirmer and time from ``accepted_by``/``accepted_at``.
    """
    if request_time.utcoffset() is None:
        raise ValueError("request_time must include a timezone")

    # MySQL DATETIME columns store UTC without a timezone offset.
    requested_at = request_time.astimezone(timezone.utc).replace(tzinfo=None)
    params = (
        json.dumps(response_data, allow_nan=False),
        expected_version,
        json.dumps({"id": actor_id, "role": actor_role}),
        requested_at,
        job_id,
        household_id,
        pending_type,
        expected_version,
        requested_at,
    )

    with closing(connection.cursor()) as cursor:
        cursor.execute(_ACCEPT_RESUME, params)
        return cursor.rowcount == 1
