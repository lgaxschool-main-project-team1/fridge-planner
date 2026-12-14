"""Exercise per-device refresh sessions against CI's disposable MySQL."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from threading import Barrier
from uuid import uuid4

from app.auth.refresh_store import (
    InvalidRefreshToken,
    issue_refresh_session,
    revoke_refresh_session,
    rotate_refresh_token,
)
from app.db.connection import open_mysql

KEY = b"k" * 32


def rejected(connection, token):
    try:
        rotate_refresh_token(connection, token, rotation_key=KEY)
    except InvalidRefreshToken:
        return True
    return False


def age_rotation(cursor, token, seconds):
    cursor.execute(
        "UPDATE auth_refresh_token "
        "SET rotated_at = TIMESTAMPADD(SECOND, -%s, UTC_TIMESTAMP(6)) WHERE token_hash = %s",
        (seconds, sha256(token.encode()).digest()),
    )


user_id = str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))

    # An expired session is cleaned up when a new login starts a session.
    stale = issue_refresh_session(connection, user_id)
    cursor.execute(
        "UPDATE auth_refresh_session s JOIN auth_refresh_token t ON t.session_id = s.id "
        "SET s.expires_at = UTC_TIMESTAMP(6) - INTERVAL 1 DAY WHERE t.token_hash = %s",
        (sha256(stale.encode()).digest(),),
    )
    first = issue_refresh_session(connection, user_id)
    cursor.execute(
        "SELECT 1 FROM auth_refresh_token WHERE token_hash = %s", (sha256(stale.encode()).digest(),)
    )
    assert cursor.fetchone() is None, "expired sessions must be removed with their tokens"

    # Normal rotation, then a retry with the used token inside the grace window
    # (lost response) returns the same successor.
    second = rotate_refresh_token(connection, first, rotation_key=KEY)
    assert second.user_id == user_id and second.refresh_token != first
    retry = rotate_refresh_token(connection, first, rotation_key=KEY)
    assert retry == second

    # Once the successor is used, the original token can no longer be retried.
    third = rotate_refresh_token(connection, second.refresh_token, rotation_key=KEY)
    assert rejected(connection, first)

    # A replay after the grace window ends the whole device session.
    fourth = rotate_refresh_token(connection, third.refresh_token, rotation_key=KEY)
    age_rotation(cursor, third.refresh_token, 120)
    assert rejected(connection, third.refresh_token)
    assert rejected(connection, fourth.refresh_token), "replay must revoke the session"

    # A rotated token older than the 24h keep window that was not pruned yet is only
    # rejected: the device that kept refreshing stays logged in.
    kept = issue_refresh_session(connection, user_id)
    kept_next = rotate_refresh_token(connection, kept, rotation_key=KEY)
    age_rotation(cursor, kept, 25 * 3600)
    assert rejected(connection, kept)
    assert rotate_refresh_token(connection, kept_next.refresh_token, rotation_key=KEY).user_id == user_id

    # Logout ends only that device's session; unknown tokens are ignored.
    other_device = issue_refresh_session(connection, user_id)
    logged_out = issue_refresh_session(connection, user_id)
    revoke_refresh_session(connection, logged_out)
    revoke_refresh_session(connection, logged_out)
    revoke_refresh_session(connection, "x" * 43)
    assert rejected(connection, logged_out)
    assert rotate_refresh_token(connection, other_device, rotation_key=KEY).user_id == user_id

# Two app requests refreshing with the same token at once both get the same successor.
with open_mysql() as connection:
    shared = issue_refresh_session(connection, user_id)
ready = Barrier(2)


def refresh(_):
    with open_mysql() as connection:
        ready.wait(timeout=15)
        return rotate_refresh_token(connection, shared, rotation_key=KEY).refresh_token


with ThreadPoolExecutor(max_workers=2) as executor:
    results = list(executor.map(refresh, range(2)))
assert results[0] == results[1]

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("DELETE FROM auth_refresh_session WHERE user_id = %s", (user_id,))
    cursor.execute("DELETE FROM app_user WHERE id = %s", (user_id,))

print(
    "MySQL refresh sessions: rotation, lost-response retry, replay revocation, 24h old-token reject, "
    "logout and concurrent refresh behave as expected."
)
