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


class MealRecordChildNotFound(Exception):
    """The requested identity is not a child in the current household profile."""


def require_meal_record_child(connection: Connection, household_id: str, child_id: str) -> None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT profile FROM household_profile WHERE household_id=%s",
            (household_id,),
        )
        row = cursor.fetchone()
    if row is None or not any(
        member["kind"] == "child" and member["member_id"] == child_id
        for member in json.loads(row[0])["members"]
    ):
        raise MealRecordChildNotFound


def read_meal_records(
    connection: Connection, household_id: str, child_id: str, start: date, end: date
) -> list[dict[str, Any]]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT record FROM meal_record
            WHERE household_id=%s AND child_id=%s AND meal_date BETWEEN %s AND %s
              AND record IS NOT NULL
            ORDER BY meal_date
            """,
            (household_id, child_id, start, end),
        )
        return [json.loads(raw) for (raw,) in cursor.fetchall()]


def read_recent_confirmed_dinners(
    connection: Connection, household_id: str, child_id: str, start: date, before: date
) -> tuple[list[dict[str, Any]], list[str]]:
    """Read confirmed meals and their known menu IDs in newest-first calendar order."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT m.record, JSON_EXTRACT(p.result, '$.menu.menu_id')
            FROM meal_record AS m
            LEFT JOIN dinner_plan AS p
              ON p.id = JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.plan_id'))
             AND p.household_id = m.household_id AND p.meal_date = m.meal_date
            WHERE m.household_id = %s AND m.child_id = %s
              AND m.meal_date >= %s AND m.meal_date < %s
              AND JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.status')) = 'confirmed'
            ORDER BY m.meal_date DESC
            """,
            (household_id, child_id, start, before),
        )
        rows = cursor.fetchall()

    dinners = []
    menu_ids = []
    for raw_record, raw_menu_id in rows:
        dinners.append(json.loads(raw_record))
        menu_id = json.loads(raw_menu_id) if raw_menu_id is not None else None
        if isinstance(menu_id, str) and menu_id.strip():
            menu_ids.append(menu_id)
    return dinners, menu_ids


def read_calendar_records(
    connection: Connection, household_id: str, child_id: str, start: date, end: date
) -> dict[date, tuple[dict[str, Any], str | None]]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT m.meal_date, m.record, i.id
            FROM meal_record AS m
            LEFT JOIN household_image AS i
              ON i.id = JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.plate_image_id'))
             AND i.household_id = m.household_id
             AND i.image_type = 'plate_after'
             AND i.status = 'finalized' AND i.finalized_object_key IS NOT NULL
            WHERE m.household_id=%s AND m.child_id=%s AND m.meal_date BETWEEN %s AND %s
              AND m.record IS NOT NULL
            """,
            (household_id, child_id, start, end),
        )
        return {day: (json.loads(raw), image_id) for day, raw, image_id in cursor.fetchall()}


def read_pending_meal_days(
    connection: Connection, household_id: str, child_id: str, start: date, end: date
) -> set[date]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT DISTINCT p.meal_date
            FROM dinner_plan AS p
            JOIN dinner_plan_child_job AS c ON c.plan_id = p.id
            JOIN agent_job AS j ON j.id = c.job_id AND j.household_id = p.household_id
            WHERE p.household_id=%s AND c.child_id=%s AND p.meal_date BETWEEN %s AND %s
              AND j.graph = 'meal_record'
              AND (j.status IN ('queued', 'resuming', 'running')
                   OR (j.status = 'waiting' AND j.deadline_at > UTC_TIMESTAMP(6)))
            """,
            (household_id, child_id, start, end),
        )
        return {day for (day,) in cursor.fetchall()}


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
    replace: Literal["always", "unconfirmed", "same_plan", "never"] = "always",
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
            if (
                replace == "never"
                or (replace == "unconfirmed" and existing["status"] != "unconfirmed")
                or (replace == "same_plan" and existing.get("plan_id") != record["plan_id"])
            ):
                return existing, True

            previous_taste = existing.get("tasted_knowingly")
            if (
                replace == "same_plan"
                and existing["status"] == record["status"] == "confirmed"
                and record.get("vegetable")
                and existing.get("vegetable") == record["vegetable"]
                and record.get("tasted_knowingly") is None
                and type(previous_taste) is bool
            ):
                # A missed correction prompt does not erase an explicit taste answer.
                record = {**record, "tasted_knowingly": previous_taste}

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
    with open_mysql() as connection:
        records = read_meal_records(connection, household_id, child_id, start, day)
    return weekly_balance(
        start, [], records, household_id=household_id, child_id=child_id, school_source_id=None
    )
