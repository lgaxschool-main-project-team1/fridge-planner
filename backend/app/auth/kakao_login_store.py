from contextlib import closing
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from pymysql.connections import Connection
from pymysql.err import IntegrityError

from app.auth.kakao import KakaoIdentity

_NONCE_TTL_SECONDS = 300
_EXPIRED_NONCE_BATCH_SIZE = 100
_DUPLICATE_KEY = 1062

_DELETE_EXPIRED_NONCES = """
DELETE FROM kakao_login_nonce
WHERE expires_at <= UTC_TIMESTAMP(6)
ORDER BY expires_at
LIMIT %s
"""

_INSERT_NONCE = """
INSERT INTO kakao_login_nonce (nonce_hash, expires_at)
VALUES (%s, TIMESTAMPADD(SECOND, %s, UTC_TIMESTAMP(6)))
"""

_CONSUME_NONCE = """
DELETE FROM kakao_login_nonce
WHERE nonce_hash = %s AND expires_at > UTC_TIMESTAMP(6)
"""

_FIND_IDENTITY = """
SELECT user_id
FROM auth_identity
WHERE issuer = %s AND subject = %s
"""

_INSERT_USER = "INSERT INTO app_user (id) VALUES (%s)"

_INSERT_IDENTITY = """
INSERT INTO auth_identity (issuer, subject, user_id)
VALUES (%s, %s, %s)
"""


class InvalidKakaoLoginNonce(ValueError):
    """The login nonce is unknown, expired, or already used."""


class _ConcurrentRegistration(RuntimeError):
    """A concurrent login registered the same external identity first."""


def issue_kakao_login_nonce(connection: Connection) -> str:
    """Remove a batch of expired challenges and issue a new one."""
    nonce = token_urlsafe(32)
    with closing(connection.cursor()) as cursor:
        cursor.execute(_DELETE_EXPIRED_NONCES, (_EXPIRED_NONCE_BATCH_SIZE,))
        cursor.execute(_INSERT_NONCE, (sha256(nonce.encode()).digest(), _NONCE_TTL_SECONDS))
    return nonce


def _finish_once(connection: Connection, identity: KakaoIdentity, nonce_hash: bytes) -> str:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(_CONSUME_NONCE, (nonce_hash,))
            if cursor.rowcount != 1:
                raise InvalidKakaoLoginNonce("Kakao login challenge is no longer valid")

            cursor.execute(_FIND_IDENTITY, (identity.issuer, identity.subject))
            row = cursor.fetchone()
            if row is not None:
                user_id = row[0]
            else:
                user_id = str(uuid4())
                cursor.execute(_INSERT_USER, (user_id,))
                try:
                    cursor.execute(_INSERT_IDENTITY, (identity.issuer, identity.subject, user_id))
                except IntegrityError as error:
                    if error.args and error.args[0] == _DUPLICATE_KEY:
                        raise _ConcurrentRegistration from error
                    raise

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return user_id


def finish_kakao_login(connection: Connection, identity: KakaoIdentity, nonce: str) -> str:
    """Consume a verified challenge and return the existing or newly created user ID."""
    nonce_hash = sha256(nonce.encode()).digest()
    try:
        return _finish_once(connection, identity, nonce_hash)
    except _ConcurrentRegistration:
        # Retry in a new transaction after the competing registration commits.
        return _finish_once(connection, identity, nonce_hash)
