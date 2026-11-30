import json
from contextlib import closing
from hashlib import sha256
from uuid import UUID

from pymysql.connections import Connection
from pymysql.err import IntegrityError

from app.db.household_invitations import InvitationKeyConflict

_ACCEPT_PATH = "/v1/invitations/accept"
_DUPLICATE_KEY = 1062

_READ_MEMBERSHIP = """
SELECT role, revoked_at
FROM household_membership
WHERE household_id = %s AND user_id = %s
"""


class InvitationUnavailable(Exception):
    """The invitation cannot be used."""


class InvitationMembershipRevoked(Exception):
    """An invitation cannot restore a revoked membership."""


class InvitationAlreadyMember(Exception):
    """An active member cannot consume an invitation."""


def accept_invitation_once(
    connection: Connection,
    *,
    user_id: str,
    token: str,
    request_key: UUID,
) -> tuple[str, str]:
    token_hash = sha256(token.encode("ascii")).digest()
    # The household is not known until the token is resolved.
    key_scope = (user_id, "", _ACCEPT_PATH, str(request_key))

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                INSERT INTO idempotency_record (
                    user_id, household_id, request_path, request_key, request_hash, created_at
                )
                VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6))
                ON DUPLICATE KEY UPDATE request_key = request_key
                """,
                (*key_scope, token_hash),
            )
            cursor.execute(
                """
                SELECT request_hash, result
                FROM idempotency_record
                WHERE user_id = %s AND household_id = %s
                    AND request_path = %s AND request_key = %s
                FOR UPDATE
                """,
                key_scope,
            )
            stored_hash, stored_result = cursor.fetchone()
            if stored_hash != token_hash:
                raise InvitationKeyConflict

            if stored_result is not None:
                saved = json.loads(stored_result)
                household_id, role = saved["household_id"], saved["role"]
                cursor.execute(_READ_MEMBERSHIP + "FOR UPDATE", (household_id, user_id))
                membership = cursor.fetchone()
                if membership is None or membership[1] is not None:
                    raise InvitationMembershipRevoked
            else:
                cursor.execute(
                    """
                    SELECT id, household_id
                    FROM household_invitation
                    WHERE token_hash = %s AND accepted_at IS NULL
                        AND expires_at > UTC_TIMESTAMP(6)
                    FOR UPDATE
                    """,
                    (token_hash,),
                )
                invitation = cursor.fetchone()
                if invitation is None:
                    raise InvitationUnavailable

                invitation_id, household_id = invitation
                try:
                    cursor.execute(
                        """
                        INSERT INTO household_membership (household_id, user_id, role)
                        VALUES (%s, %s, 'member')
                        """,
                        (household_id, user_id),
                    )
                except IntegrityError as error:
                    if not error.args or error.args[0] != _DUPLICATE_KEY:
                        raise
                    cursor.execute(_READ_MEMBERSHIP + "FOR SHARE", (household_id, user_id))
                    membership = cursor.fetchone()
                    if membership is None:
                        raise
                    if membership[1] is not None:
                        raise InvitationMembershipRevoked from error
                    raise InvitationAlreadyMember from error

                role = "member"

                cursor.execute(
                    """
                    UPDATE household_invitation
                    SET accepted_at = UTC_TIMESTAMP(6), accepted_by = %s
                    WHERE id = %s AND accepted_at IS NULL
                        AND expires_at > UTC_TIMESTAMP(6)
                    """,
                    (user_id, invitation_id),
                )
                if cursor.rowcount != 1:
                    raise InvitationUnavailable

                cursor.execute(
                    """
                    UPDATE idempotency_record
                    SET result = %s
                    WHERE user_id = %s AND household_id = %s
                        AND request_path = %s AND request_key = %s
                    """,
                    (
                        json.dumps({"household_id": household_id, "role": role}),
                        *key_scope,
                    ),
                )

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return household_id, role
