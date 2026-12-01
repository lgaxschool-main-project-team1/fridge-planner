import base64
import hmac
import json
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from pymysql.connections import Connection

from app.db.idempotency import claim_request_key, save_request_result

_INVITATION_PATH = "/v1/households/{hid}/invitations"
_INVITATION_TTL = timedelta(hours=24)
_REQUEST_HASH = sha256(b'{"role":"member"}').digest()


class InvitationHouseholdNotFound(Exception):
    """The household is missing or the caller has no active membership."""


class InvitationForbidden(Exception):
    """Only an active parent can issue an invitation."""


class InvitationKeyConflict(Exception):
    """The same idempotency key was used for a different request."""


@dataclass(frozen=True)
class IssuedInvitation:
    invitation_id: str
    token: str
    expires_at: datetime


def _invitation_token(signing_key: bytes, invitation_id: str) -> str:
    digest = hmac.digest(
        signing_key,
        b"oneeat-household-invitation:v1:" + invitation_id.encode("ascii"),
        "sha256",
    )
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def issue_member_invitation_once(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    request_key: UUID,
    signing_key: bytes,
) -> IssuedInvitation:
    if len(signing_key) != 32:
        raise ValueError("The invitation signing key must contain 32 bytes")

    key_scope = (user_id, household_id, _INVITATION_PATH, str(request_key))

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role
                FROM household_membership
                WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
                FOR UPDATE
                """,
                (household_id, user_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise InvitationHouseholdNotFound
            if membership[0] != "parent":
                raise InvitationForbidden

            stored_hash, stored_result = claim_request_key(cursor, key_scope, _REQUEST_HASH)
            if stored_hash != _REQUEST_HASH:
                raise InvitationKeyConflict

            if stored_result is not None:
                saved = json.loads(stored_result)
                invitation_id = saved["invitation_id"]
                expires_at = datetime.fromisoformat(saved["expires_at"])
                token = _invitation_token(signing_key, invitation_id)
                cursor.execute(
                    "SELECT token_hash FROM household_invitation WHERE id = %s",
                    (invitation_id,),
                )
                stored_token = cursor.fetchone()
                if stored_token is None or not hmac.compare_digest(
                    stored_token[0], sha256(token.encode("ascii")).digest()
                ):
                    raise ValueError("Stored invitation token could not be reproduced")
            else:
                invitation_id = str(uuid4())
                token = _invitation_token(signing_key, invitation_id)
                cursor.execute("SELECT UTC_TIMESTAMP(6)")
                created_at = cursor.fetchone()[0].replace(tzinfo=UTC)
                expires_at = created_at + _INVITATION_TTL
                cursor.execute(
                    """
                    INSERT INTO household_invitation (
                        id, household_id, created_by, token_hash, created_at, expires_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        invitation_id,
                        household_id,
                        user_id,
                        sha256(token.encode("ascii")).digest(),
                        created_at.replace(tzinfo=None),
                        expires_at.replace(tzinfo=None),
                    ),
                )
                save_request_result(
                    cursor,
                    key_scope,
                    {
                        "invitation_id": invitation_id,
                        "expires_at": expires_at.isoformat(),
                    },
                )

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return IssuedInvitation(invitation_id, token, expires_at)
