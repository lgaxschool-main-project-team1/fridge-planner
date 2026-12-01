import json
from contextlib import closing
from hashlib import sha256
from uuid import UUID

from pymysql.connections import Connection
from pymysql.err import IntegrityError

from app.db.households.invitations import InvitationKeyConflict
from app.db.idempotency import claim_request_key, save_request_result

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
            stored_hash, stored_result = claim_request_key(cursor, key_scope, token_hash)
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

                save_request_result(cursor, key_scope, {"household_id": household_id, "role": role})

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return household_id, role
