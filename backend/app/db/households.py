import json
from contextlib import closing
from hashlib import sha256
from uuid import UUID, uuid4

from pymysql.connections import Connection

from app.auth.membership_reader import HouseholdRole

_CREATE_PATH = "/v1/households"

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

_SAVE_RESULT = """
UPDATE idempotency_record
SET result = %s
WHERE user_id = %s AND household_id = %s AND request_path = %s AND request_key = %s
"""


class HouseholdCreationConflict(Exception):
    """The request key has already been used with a different display name."""


class HouseholdDetailForbidden(Exception):
    """An active member cannot access the household roster."""


def read_household_detail(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
) -> tuple[str, list[tuple[str, str | None, HouseholdRole]]] | None:
    """Return the roster only for an active parent of this household."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT h.display_name, viewer.role, roster.user_id, roster.nickname, roster.role
            FROM household AS h
            JOIN household_membership AS viewer
                ON viewer.household_id = h.id
                AND viewer.user_id = %s
                AND viewer.revoked_at IS NULL
            LEFT JOIN household_membership AS roster
                ON roster.household_id = h.id
                AND roster.revoked_at IS NULL
                AND viewer.role = 'parent'
            WHERE h.id = %s
            ORDER BY roster.created_at, roster.user_id
            """,
            (user_id, household_id),
        )
        rows = cursor.fetchall()

    if not rows:
        return None
    display_name, viewer_role, *_ = rows[0]
    if viewer_role != "parent":
        raise HouseholdDetailForbidden

    return display_name, [(member_id, nickname, role) for _, _, member_id, nickname, role in rows]


def create_household_once(
    connection: Connection,
    *,
    user_id: str,
    display_name: str,
    request_key: UUID,
) -> str:
    """Create a household with its parent membership, or replay its creation."""
    key_scope = (user_id, "", _CREATE_PATH, str(request_key))
    request_hash = sha256(display_name.encode("utf-8")).digest()

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(_RESERVE_KEY, (*key_scope, request_hash))
            cursor.execute(_READ_RECORD, key_scope)
            stored_hash, stored_result = cursor.fetchone()

            if stored_hash != request_hash:
                raise HouseholdCreationConflict

            if stored_result is None:
                household_id = str(uuid4())
                cursor.execute(
                    "INSERT INTO household (id, display_name) VALUES (%s, %s)",
                    (household_id, display_name),
                )
                cursor.execute(
                    """
                    INSERT INTO household_membership (household_id, user_id, role)
                    VALUES (%s, %s, 'parent')
                    """,
                    (household_id, user_id),
                )
                cursor.execute(
                    _SAVE_RESULT,
                    (json.dumps({"household_id": household_id}), *key_scope),
                )
            else:
                household_id = json.loads(stored_result)["household_id"]

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return household_id
