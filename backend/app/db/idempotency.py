"""``Idempotency-Key`` records shared by the create endpoints.

A request key is scoped by user, household, request path and key. The first
request reserves the row with its input hash; a repeat with the same hash
replays the saved ``result``, and a different hash is a conflict (409).
Call these inside the caller's transaction so the reservation, the work and
the saved result commit together.
"""

import json
from typing import Any

KeyScope = tuple[str, str, str, str]

_RESERVE = """
INSERT INTO idempotency_record (
    user_id, household_id, request_path, request_key, request_hash, created_at
)
VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6))
ON DUPLICATE KEY UPDATE request_key = request_key
"""

_READ_FOR_UPDATE = """
SELECT request_hash, result
FROM idempotency_record
WHERE user_id = %s AND household_id = %s AND request_path = %s AND request_key = %s
FOR UPDATE
"""

_SAVE_RESULT = """
UPDATE idempotency_record
SET result = %s
WHERE user_id = %s AND household_id = %s AND request_path = %s AND request_key = %s
"""


def claim_request_key(cursor, key_scope: KeyScope, request_hash: bytes) -> tuple[bytes, Any]:
    """Reserve the key if new, lock it and return ``(stored_hash, stored_result)``."""
    cursor.execute(_RESERVE, (*key_scope, request_hash))
    cursor.execute(_READ_FOR_UPDATE, key_scope)
    stored_hash, stored_result = cursor.fetchone()
    return stored_hash, stored_result


def save_request_result(cursor, key_scope: KeyScope, result: dict[str, Any]) -> None:
    """Store the result that later requests with the same key replay."""
    cursor.execute(_SAVE_RESULT, (json.dumps(result), *key_scope))
