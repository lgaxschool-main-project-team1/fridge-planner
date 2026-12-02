"""Persist one current dinner record per child and day, with job replay receipts."""

import json
import time
from contextlib import closing, suppress
from datetime import date, timedelta
from typing import Any

from pymysql.err import MySQLError, OperationalError

from app.db.connection import open_mysql
from app.planning.meal_records import weekly_balance

_RETRYABLE_MYSQL_CODES = frozenset({1205, 1213, 2006, 2013})
_SAVE_ATTEMPTS = 3


def save_meal_record(record: dict[str, Any], job_id: str) -> dict[str, Any]:
    """Retry transient failures, including a lost commit acknowledgement."""
    for attempt in range(1, _SAVE_ATTEMPTS):
        try:
            return _save_meal_record_once(record, job_id)
        except OperationalError as error:
            if not error.args or error.args[0] not in _RETRYABLE_MYSQL_CODES:
                raise
            time.sleep(0.2 * attempt)
    return _save_meal_record_once(record, job_id)


def _save_meal_record_once(record: dict[str, Any], job_id: str) -> dict[str, Any]:
    key = (record["household_id"], record["child_id"], record["date"])
    with open_mysql() as connection:
        connection.begin()
        try:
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
                    connection.rollback()
                    return json.loads(replay[0])

                cursor.execute(
                    """
                    SELECT revision FROM meal_record
                    WHERE household_id=%s AND child_id=%s AND meal_date=%s
                    FOR UPDATE
                    """,
                    key,
                )
                revision = cursor.fetchone()[0] + 1
                saved = {**record, "revision": revision}
                encoded = json.dumps(saved, allow_nan=False)
                cursor.execute(
                    """
                    UPDATE meal_record SET revision=%s, record=%s
                    WHERE household_id=%s AND child_id=%s AND meal_date=%s
                    """,
                    (revision, encoded, *key),
                )
                cursor.execute(
                    "INSERT INTO meal_record_write (job_id, record) VALUES (%s, %s)",
                    (job_id, encoded),
                )
            connection.commit()
            return saved
        except Exception:
            with suppress(MySQLError):
                connection.rollback()
            raise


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
