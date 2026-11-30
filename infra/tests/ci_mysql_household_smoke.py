"""Verify household creation against the disposable CI MySQL database."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.households import HouseholdCreationConflict, create_household_once
from pymysql.err import IntegrityError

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
