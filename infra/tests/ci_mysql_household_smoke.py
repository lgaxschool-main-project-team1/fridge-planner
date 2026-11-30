"""Verify household creation against the disposable CI MySQL database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from secrets import token_bytes
from threading import Barrier
from uuid import uuid4

from pymysql.err import IntegrityError

from app.db.connection import open_mysql
from app.db.household_invitations import issue_member_invitation_once
from app.db.households import (
    HouseholdCreationConflict,
    HouseholdDetailForbidden,
    create_household_once,
    read_household_detail,
)

user_id = str(uuid4())
request_key = uuid4()
display_name = "CI 가구"
concurrent_requests = 5
ready = Barrier(concurrent_requests)

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user_id,))


def create_concurrently(_attempt):
    with open_mysql() as connection:
        ready.wait(timeout=15)
        return create_household_once(
            connection, user_id=user_id, display_name=display_name, request_key=request_key
        )


with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
    household_ids = list(executor.map(create_concurrently, range(concurrent_requests)))

household_id = household_ids[0]
assert household_ids == [household_id] * concurrent_requests

with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert (
        create_household_once(
            connection, user_id=user_id, display_name=display_name, request_key=request_key
        )
        == household_id
    )
    try:
        create_household_once(
            connection, user_id=user_id, display_name="다른 이름", request_key=request_key
        )
    except HouseholdCreationConflict:
        pass
    else:
        raise AssertionError("Reusing the key for a different name must fail")

    cursor.execute(
        """
        SELECT h.id, h.display_name, m.role
        FROM household AS h JOIN household_membership AS m ON m.household_id = h.id
        WHERE m.user_id = %s
        """,
        (user_id,),
    )
    assert cursor.fetchall() == ((household_id, display_name, "parent"),)

    missing_user_id = str(uuid4())
    rollback_name = f"CI rollback {missing_user_id}"
    try:
        create_household_once(
            connection, user_id=missing_user_id, display_name=rollback_name, request_key=uuid4()
        )
    except IntegrityError as error:
        assert error.args[0] == 1452
    else:
        raise AssertionError("A missing parent must fail the membership insert")

    cursor.execute("SELECT COUNT(*) FROM household WHERE display_name = %s", (rollback_name,))
    assert cursor.fetchone() == (0,)
    cursor.execute("SELECT COUNT(*) FROM idempotency_record WHERE user_id = %s", (missing_user_id,))
    assert cursor.fetchone() == (0,)

print("MySQL household creation, replay, conflict, concurrent requests and rollback verified.")

member_id, revoked_id, outsider_id = (str(uuid4()) for _ in range(3))
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.executemany(
        "INSERT INTO app_user (id) VALUES (%s)",
        [(member_id,), (revoked_id,), (outsider_id,)],
    )
    cursor.execute(
        """
        INSERT INTO household_membership (household_id, user_id, role, nickname, revoked_at)
        VALUES (%s, %s, 'member', '가족', NULL),
               (%s, %s, 'member', '철회됨', UTC_TIMESTAMP(6))
        """,
        (household_id, member_id, household_id, revoked_id),
    )
    detail = read_household_detail(connection, household_id=household_id, user_id=user_id)
    assert detail == (display_name, [(user_id, None, "parent"), (member_id, "가족", "member")])
    for hidden_user_id in (outsider_id, revoked_id):
        assert (
            read_household_detail(connection, household_id=household_id, user_id=hidden_user_id)
            is None
        )
    assert read_household_detail(connection, household_id=str(uuid4()), user_id=user_id) is None
    try:
        read_household_detail(connection, household_id=household_id, user_id=member_id)
    except HouseholdDetailForbidden:
        pass
    else:
        raise AssertionError("An active member must not see the roster")

print("MySQL household detail, nickname and membership access verified.")

invitation_key = uuid4()
invitation_signing_key = token_bytes(32)
invitation_barrier = Barrier(concurrent_requests)


def issue_invitation(connection):
    return issue_member_invitation_once(
        connection,
        household_id=household_id,
        user_id=user_id,
        request_key=invitation_key,
        signing_key=invitation_signing_key,
    )


def issue_concurrently(_attempt):
    with open_mysql() as connection:
        invitation_barrier.wait(timeout=15)
        return issue_invitation(connection)


with ThreadPoolExecutor(max_workers=concurrent_requests) as executor:
    invitations = list(executor.map(issue_concurrently, range(concurrent_requests)))

first = invitations[0]
assert all(invitation == first for invitation in invitations)
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    assert issue_invitation(connection) == first
    cursor.execute(
        """
        SELECT id, token_hash, TIMESTAMPDIFF(SECOND, created_at, expires_at)
        FROM household_invitation WHERE household_id = %s
        """,
        (household_id,),
    )
    token_hash = sha256(first.token.encode("ascii")).digest()
    assert cursor.fetchall() == ((first.invitation_id, token_hash, 86400),)
    cursor.execute(
        "SELECT result FROM idempotency_record WHERE user_id = %s AND request_key = %s",
        (user_id, str(invitation_key)),
    )
    assert first.token not in cursor.fetchone()[0]

print("MySQL household invitation, replay, concurrency, hash storage and expiration verified.")
