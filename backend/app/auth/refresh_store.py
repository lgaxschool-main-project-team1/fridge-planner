"""Per-device refresh sessions that keep the app signed in on that device.

Only SHA-256 hashes of refresh tokens are stored. Each refresh uses the presented token
once and hands back its successor. The successor is derived from the presented token
with a server key, so a retry after a lost response (same token, within the grace window)
gets the same successor instead of forking the chain. A token presented again after the
grace window is treated as a replay and ends the whole device session.
"""

import hmac
from base64 import urlsafe_b64encode
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from pymysql.connections import Connection

REFRESH_SESSION_IDLE_DAYS = 60
REFRESH_RETRY_GRACE_SECONDS = 60
_ROTATED_TOKEN_KEEP_HOURS = 24
_EXPIRED_SESSION_BATCH_SIZE = 100

_DELETE_EXPIRED_SESSIONS = """
DELETE FROM auth_refresh_session
WHERE expires_at <= UTC_TIMESTAMP(6)
ORDER BY expires_at
LIMIT %s
"""

_INSERT_SESSION = """
INSERT INTO auth_refresh_session (id, user_id, expires_at)
VALUES (%s, %s, TIMESTAMPADD(DAY, %s, UTC_TIMESTAMP(6)))
"""

_INSERT_TOKEN = "INSERT INTO auth_refresh_token (token_hash, session_id) VALUES (%s, %s)"

_LOCK_TOKEN = """
SELECT t.session_id,
       s.user_id,
       t.rotated_at IS NOT NULL,
       t.rotated_at > TIMESTAMPADD(SECOND, -%s, UTC_TIMESTAMP(6)),
       t.rotated_at <= TIMESTAMPADD(HOUR, -%s, UTC_TIMESTAMP(6)),
       s.revoked_at IS NULL AND s.expires_at > UTC_TIMESTAMP(6)
FROM auth_refresh_token AS t
JOIN auth_refresh_session AS s ON s.id = t.session_id
WHERE t.token_hash = %s
FOR UPDATE
"""

_LOCK_SUCCESSOR = """
SELECT rotated_at IS NULL
FROM auth_refresh_token
WHERE token_hash = %s AND session_id = %s
FOR UPDATE
"""

_MARK_ROTATED = "UPDATE auth_refresh_token SET rotated_at = UTC_TIMESTAMP(6) WHERE token_hash = %s"

_EXTEND_SESSION = """
UPDATE auth_refresh_session
SET expires_at = TIMESTAMPADD(DAY, %s, UTC_TIMESTAMP(6))
WHERE id = %s
"""

_PRUNE_ROTATED = """
DELETE FROM auth_refresh_token
WHERE session_id = %s
  AND rotated_at < TIMESTAMPADD(HOUR, -%s, UTC_TIMESTAMP(6))
"""

_REVOKE_SESSION = """
UPDATE auth_refresh_session
SET revoked_at = UTC_TIMESTAMP(6), expires_at = UTC_TIMESTAMP(6)
WHERE id = %s AND revoked_at IS NULL
"""

_FIND_SESSION = "SELECT session_id FROM auth_refresh_token WHERE token_hash = %s"


class InvalidRefreshToken(ValueError):
    """The refresh token is unknown, expired, revoked, or was replayed."""


@dataclass(frozen=True)
class RefreshResult:
    user_id: str
    refresh_token: str


def _hash(token: str) -> bytes:
    return sha256(token.encode()).digest()


def _successor(rotation_key: bytes, token: str) -> str:
    digest = hmac.new(rotation_key, token.encode(), sha256).digest()
    return urlsafe_b64encode(digest).rstrip(b"=").decode()


def _run(connection: Connection, work):
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            result = work(cursor)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return result


def issue_refresh_session(connection: Connection, user_id: str) -> str:
    """Start a new device session for a fresh login and return its first refresh token."""
    token = token_urlsafe(32)
    session_id = str(uuid4())

    def work(cursor):
        cursor.execute(_DELETE_EXPIRED_SESSIONS, (_EXPIRED_SESSION_BATCH_SIZE,))
        cursor.execute(_INSERT_SESSION, (session_id, user_id, REFRESH_SESSION_IDLE_DAYS))
        cursor.execute(_INSERT_TOKEN, (_hash(token), session_id))

    _run(connection, work)
    return token


def rotate_refresh_token(
    connection: Connection, token: str, *, rotation_key: bytes
) -> RefreshResult:
    """Use a refresh token once and return the user and the successor token.

    Raises InvalidRefreshToken; a replay after the grace window also revokes the session.
    """
    successor = _successor(rotation_key, token)
    successor_hash = _hash(successor)
    replayed = False

    def work(cursor):
        nonlocal replayed
        cursor.execute(
            _LOCK_TOKEN,
            (REFRESH_RETRY_GRACE_SECONDS, _ROTATED_TOKEN_KEEP_HOURS, _hash(token)),
        )
        row = cursor.fetchone()
        if row is None:
            raise InvalidRefreshToken("Unknown refresh token")
        session_id, user_id, rotated, within_grace, past_keep_window, active = row
        if not active:
            raise InvalidRefreshToken("Refresh session ended")

        if rotated:
            if past_keep_window:
                # Same as a pruned row: reject without ending the session (docs/08).
                raise InvalidRefreshToken("Rotated refresh token is too old")
            if not within_grace:
                cursor.execute(_REVOKE_SESSION, (session_id,))
                replayed = True
                return None
            # A retry after a lost response: hand back the same successor if unused.
            cursor.execute(_LOCK_SUCCESSOR, (successor_hash, session_id))
            successor_row = cursor.fetchone()
            if successor_row is None or not successor_row[0]:
                raise InvalidRefreshToken("Refresh token was already replaced")
        else:
            cursor.execute(_MARK_ROTATED, (_hash(token),))
            cursor.execute(_INSERT_TOKEN, (successor_hash, session_id))

        cursor.execute(_EXTEND_SESSION, (REFRESH_SESSION_IDLE_DAYS, session_id))
        cursor.execute(_PRUNE_ROTATED, (session_id, _ROTATED_TOKEN_KEEP_HOURS))
        return RefreshResult(user_id=user_id, refresh_token=successor)

    result = _run(connection, work)
    if replayed:
        # The revocation is committed before the caller sees the rejection.
        raise InvalidRefreshToken("Refresh token was replayed")
    return result


def revoke_refresh_session(connection: Connection, token: str) -> None:
    """End the device session that issued this token. Unknown tokens are ignored."""

    def work(cursor):
        cursor.execute(_FIND_SESSION, (_hash(token),))
        row = cursor.fetchone()
        if row is not None:
            cursor.execute(_REVOKE_SESSION, (row[0],))

    _run(connection, work)
