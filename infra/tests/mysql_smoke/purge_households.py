"""Purge one beta household on MySQL and leave every other household untouched (#386)."""

from contextlib import closing
from datetime import UTC, date, datetime
from uuid import uuid4

import pymysql

from app.db.connection import open_mysql
from app.jobs.purge_households import HOUSEHOLD_TABLES, PurgeRefused, purge

beta, other = str(uuid4()), str(uuid4())
solo, shared, other_parent = str(uuid4()), str(uuid4()), str(uuid4())
now = datetime.now(UTC).replace(tzinfo=None)


def seed(cursor, household: str, parents: list[str]) -> dict:
    cursor.execute(
        "INSERT INTO household (id, display_name) VALUES (%s, 'Purge smoke')",
        (household,),
    )
    for user in parents:
        cursor.execute(
            "INSERT INTO household_membership (household_id, user_id, role) "
            "VALUES (%s, %s, 'parent')",
            (household, user),
        )
    owner = parents[0]
    cursor.execute(
        "INSERT INTO household_consent_history (household_id, version, service_use, "
        "allergy_sensitive_data, product_improvement, partner_display, changed_by, changed_at) "
        "VALUES (%s, 1, TRUE, TRUE, FALSE, TRUE, %s, %s)",
        (household, owner, now),
    )
    cursor.execute(
        "INSERT INTO household_profile (household_id, version, profile) VALUES (%s, 1, '{}')",
        (household,),
    )
    image = str(uuid4())
    cursor.execute(
        "INSERT INTO household_image (id, household_id, uploaded_by, image_type, status, "
        "original_object_key, created_at, updated_at) "
        "VALUES (%s, %s, %s, 'fridge', 'stored', %s, %s, %s)",
        (image, household, owner, f"smoke/{household}/{image}", now, now),
    )
    plate = str(uuid4())
    cursor.execute(
        "INSERT INTO household_image (id, household_id, uploaded_by, image_type, status, "
        "original_object_key, created_at, updated_at) "
        "VALUES (%s, %s, %s, 'plate_after', 'stored', %s, %s, %s)",
        (plate, household, owner, f"smoke/{household}/{plate}", now, now),
    )
    waiting = str(uuid4())
    cursor.execute(
        "INSERT INTO agent_job (id, household_id, created_by, graph, status, "
        "created_at, updated_at) VALUES (%s, %s, %s, 'meal_record', 'waiting', %s, %s)",
        (waiting, household, owner, now, now),
    )
    job = str(uuid4())
    cursor.execute(
        "INSERT INTO agent_job (id, household_id, created_by, graph, status, "
        "created_at, updated_at) VALUES (%s, %s, %s, 'dinner_plan', 'done', %s, %s)",
        (job, household, owner, now, now),
    )
    plan = str(uuid4())
    cursor.execute(
        "INSERT INTO dinner_plan (id, source_job_id, household_id, meal_date, version, "
        "approved_by, approved_at, result) VALUES (%s, %s, %s, %s, 1, %s, %s, '{}')",
        (plan, job, household, date.today(), owner, now),
    )
    meal_job = str(uuid4())
    cursor.execute(
        "INSERT INTO agent_job (id, household_id, created_by, graph, status, "
        "created_at, updated_at) VALUES (%s, %s, %s, 'meal_record', 'done', %s, %s)",
        (meal_job, household, owner, now, now),
    )
    child = str(uuid4())
    cursor.execute(
        "INSERT INTO dinner_plan_child_job (plan_id, child_id, job_id) VALUES (%s, %s, %s)",
        (plan, child, meal_job),
    )
    cursor.execute(
        "INSERT INTO meal_record (household_id, child_id, meal_date, revision, record) "
        "VALUES (%s, %s, %s, 1, '{}')",
        (household, child, date.today()),
    )
    cursor.execute(
        "INSERT INTO household_ingredient_stock (household_id, ingredient_id, present, "
        "checked_at, version) VALUES (%s, 'egg', TRUE, %s, 1)",
        (household, now),
    )
    # The calendar copy key is deleted even when finalized_object_key is still NULL.
    keys = [
        f"smoke/{household}/{image}",
        f"smoke/{household}/{plate}",
        f"images/{household}/plate_after/{plate}/calendar",
    ]
    return {"keys": sorted(keys), "jobs": [job, meal_job, waiting], "waiting": waiting}


def count(cursor, household: str) -> int:
    total = 0
    for table, column, scope in HOUSEHOLD_TABLES:
        if scope == "household":
            cursor.execute(
                f"SELECT COUNT(*) FROM {table} WHERE {column}=%s",
                (household,),
            )
            total += cursor.fetchone()[0]
    return total


with open_mysql() as connection:
    connection.autocommit(True)
    with closing(connection.cursor()) as cursor:
        for user in (solo, shared, other_parent):
            cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user,))
        cursor.execute(
            "INSERT INTO auth_refresh_session (id, user_id, expires_at) VALUES (%s, %s, %s)",
            (str(uuid4()), solo, now),
        )
        seeded = seed(cursor, beta, [solo, shared])
        # Household creation and invitation replays: kept under household_id ''.
        # The kept member's replay of the purged household goes, the other stays.
        for user, home in ((solo, beta), (shared, beta), (shared, other)):
            cursor.execute(
                "INSERT INTO idempotency_record (user_id, household_id, request_path, "
                "request_key, request_hash, result, created_at) "
                "VALUES (%s, '', '/v1/households', %s, %s, %s, %s)",
                (user, str(uuid4()), b"\0" * 32, f'{{"household_id": "{home}"}}', now),
            )
        seed(cursor, other, [other_parent, shared])
        before_other = count(cursor, other)
        assert count(cursor, beta) > 0

    connection.autocommit(False)
    dry = purge(connection, [beta], apply=False)
    assert dry["applied"] is False
    assert (dry["photo_objects"], dry["checkpoint_threads"]) == (3, 3)
    assert dry["rows"]["idempotency_record_replay"] == 2, "replay rows missing from preview"
    assert (dry["users_deleted"], dry["users_kept"]) == (1, 1)
    with closing(connection.cursor()) as cursor:
        assert count(cursor, beta) > 0, "dry-run changed rows"

    # A running job blocks the purge.
    with closing(connection.cursor()) as cursor:
        cursor.execute("UPDATE agent_job SET status='running' WHERE id=%s", (seeded["jobs"][0],))
    connection.commit()
    try:
        purge(connection, [beta], apply=False)
    except PurgeRefused as error:
        assert str(error) == "active_jobs"
    else:
        raise AssertionError("running job did not block the purge")
    with closing(connection.cursor()) as cursor:
        cursor.execute("UPDATE agent_job SET status='done' WHERE id=%s", (seeded["jobs"][0],))
    connection.commit()

    # While objects are being deleted, the household's rows stay locked: a new upload,
    # a plate crop or a new or resumed job (shared household lock) waits, and the
    # waiting job was already expired so a late answer cannot resume it.
    late = str(uuid4())
    blocked = []

    def blocked_meanwhile(statement: str, args: tuple) -> None:
        with open_mysql() as other_connection, closing(other_connection.cursor()) as c:
            c.execute("SET SESSION innodb_lock_wait_timeout = 1")
            try:
                c.execute(statement, args)
            except pymysql.err.OperationalError as error:
                blocked.append(error.args[0] == 1205)  # lock wait timeout
            else:
                blocked.append(False)
            other_connection.rollback()

    objects, threads = [], []

    def delete_object(key: str) -> None:
        if not objects:
            with open_mysql() as other_connection, closing(other_connection.cursor()) as c:
                c.execute("SELECT status FROM agent_job WHERE id=%s", (seeded["waiting"],))
                assert c.fetchone()[0] == "expired", "waiting job not expired before deletes"
            blocked_meanwhile(
                "INSERT INTO household_image (id, household_id, uploaded_by, image_type, "
                "status, original_object_key, created_at, updated_at) "
                "VALUES (%s, %s, %s, 'fridge', 'uploading', %s, %s, %s)",
                (late, beta, solo, f"smoke/{beta}/{late}", now, now),
            )
            blocked_meanwhile(
                "UPDATE household_image SET status='finalizing' "
                "WHERE household_id=%s AND image_type='plate_after'",
                (beta,),
            )
            blocked_meanwhile("SELECT id FROM household WHERE id=%s FOR SHARE", (beta,))
        objects.append(key)

    report = purge(
        connection,
        [beta],
        apply=True,
        delete_object=delete_object,
        delete_checkpoint=threads.append,
    )
    assert blocked == [True, True, True], f"not blocked during the purge: {blocked}"
    assert report["applied"] is True
    assert report["photo_objects"] == len(seeded["keys"])
    assert sorted(objects) == seeded["keys"]
    assert sorted(threads) == sorted(seeded["jobs"])
    with closing(connection.cursor()) as cursor:
        assert count(cursor, beta) == 0
        cursor.execute(
            "SELECT COUNT(*) FROM dinner_plan_child_job WHERE job_id IN (%s, %s, %s)",
            tuple(seeded["jobs"]),
        )
        assert cursor.fetchone()[0] == 0
        assert count(cursor, other) == before_other, "another household changed"
        cursor.execute("SELECT id FROM app_user WHERE id IN (%s, %s)", (solo, shared))
        assert [row[0] for row in cursor.fetchall()] == [shared]
        cursor.execute("SELECT COUNT(*) FROM auth_refresh_session WHERE user_id=%s", (solo,))
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT COUNT(*) FROM idempotency_record WHERE user_id=%s", (solo,))
        assert cursor.fetchone()[0] == 0, "creation replay of a deleted user remained"
        cursor.execute(
            "SELECT result->>'$.household_id' FROM idempotency_record "
            "WHERE user_id=%s AND household_id=''",
            (shared,),
        )
        assert [row[0] for row in cursor.fetchall()] == [other], "purged household replayed"
    assert (report["users_deleted"], report["users_kept"]) == (1, 1)
    connection.commit()

print("household purge smoke ok")
