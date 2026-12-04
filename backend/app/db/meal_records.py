"""Persist one current dinner record per child and day, with job replay receipts."""

import json
import time
from contextlib import closing, suppress
from datetime import date, timedelta
from typing import Any, Literal

from pymysql.connections import Connection
from pymysql.err import MySQLError, OperationalError

from app.db.connection import open_mysql
from app.planning.meal_records import weekly_balance

_RETRYABLE_MYSQL_CODES = frozenset({1205, 1213, 2006, 2013})
_SAVE_ATTEMPTS = 3


def enqueue_meal_photo_cleanup(
    cursor, *, job_id: str, household_id: str, image_id: str, crop: dict | None
) -> bool:
    cursor.execute(
        """
        INSERT INTO meal_photo_cleanup
            (job_id, household_id, image_id, calendar_crop, created_at)
        SELECT %s, household_id, id, %s, UTC_TIMESTAMP(6)
        FROM household_image
        WHERE id=%s AND household_id=%s AND image_type='plate_after'
          AND status IN ('stored', 'finalizing', 'deleting')
        ON DUPLICATE KEY UPDATE job_id=meal_photo_cleanup.job_id
        """,
        (job_id, json.dumps(crop) if crop is not None else None, image_id, household_id),
    )
    return cursor.rowcount == 1


def save_meal_record(
    record: dict[str, Any], job_id: str, *, photo_cleanup: dict[str, dict | None] | None = None
) -> dict[str, Any]:
    """Retry transient failures, including a lost commit acknowledgement."""
    for attempt in range(1, _SAVE_ATTEMPTS):
        try:
            return _save_meal_record_once(record, job_id, photo_cleanup)
        except OperationalError as error:
            if not error.args or error.args[0] not in _RETRYABLE_MYSQL_CODES:
                raise
            time.sleep(0.2 * attempt)
    return _save_meal_record_once(record, job_id, photo_cleanup)


def _save_meal_record_once(
    record: dict[str, Any], job_id: str, photo_cleanup: dict[str, dict | None] | None
) -> dict[str, Any]:
    with open_mysql() as connection:
        connection.begin()
        try:
            saved, _ = write_meal_record(connection, record, job_id)
            if photo_cleanup:
                with closing(connection.cursor()) as cursor:
                    for image_id, crop in photo_cleanup.items():
                        enqueue_meal_photo_cleanup(
                            cursor,
                            job_id=job_id,
                            household_id=record["household_id"],
                            image_id=image_id,
                            crop=crop,
                        )
            connection.commit()
            return saved
        except Exception:
            with suppress(MySQLError):
                connection.rollback()
            raise


def write_meal_record(
    connection: Connection,
    record: dict[str, Any],
    job_id: str,
    *,
    replace: Literal["always", "unconfirmed", "never"] = "always",
) -> tuple[dict[str, Any], bool]:
    """Write with the caller's transaction; return the row and whether it was preserved."""
    key = (record["household_id"], record["child_id"], record["date"])
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            INSERT INTO meal_record (household_id, child_id, meal_date, revision, record)
            VALUES (%s, %s, %s, 0, NULL)
            ON DUPLICATE KEY UPDATE revision = revision
            """,
            key,
        )
        cursor.execute("SELECT record FROM meal_record_write WHERE job_id=%s", (job_id,))
        replay = cursor.fetchone()
        if replay is not None:
            return json.loads(replay[0]), False

        cursor.execute(
            """
            SELECT revision, record FROM meal_record
            WHERE household_id=%s AND child_id=%s AND meal_date=%s
            FOR UPDATE
            """,
            key,
        )
        revision, stored = cursor.fetchone()
        if stored is not None and replace != "always":
            existing = json.loads(stored)
            if replace == "never" or existing["status"] != "unconfirmed":
                return existing, True

        saved = {**record, "revision": revision + 1}
        encoded = json.dumps(saved, allow_nan=False)
        cursor.execute(
            """
            UPDATE meal_record SET revision=%s, record=%s
            WHERE household_id=%s AND child_id=%s AND meal_date=%s
            """,
            (revision + 1, encoded, *key),
        )
        cursor.execute(
            "INSERT INTO meal_record_write (job_id, record) VALUES (%s, %s)",
            (job_id, encoded),
        )
    return saved, False


def refresh_dinner_balance(household_id: str, child_id: str, meal_date: str) -> dict[str, Any]:
    day = date.fromisoformat(meal_date)
    start = day - timedelta(days=6)
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT record FROM meal_record
            WHERE household_id=%s AND child_id=%s AND meal_date BETWEEN %s AND %s
            """,
            (household_id, child_id, start, day),
        )
        records = [json.loads(raw) for (raw,) in cursor.fetchall()]
    return weekly_balance(
        start, [], records, household_id=household_id, child_id=child_id, school_source_id=None
    )
