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


def read_shared_taste_records(connection: Connection) -> list[dict[str, Any]]:
    """Challenge taste answers of every household that agreed to 추천 개선 (#309).

    Only the latest consent counts, so turning it off removes the household from the next
    read. No child ID, date or photo leaves this query.
    shortcut: scans all meal records, cache the aggregate when they reach tens of thousands.
    """
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT m.household_id,
                   JSON_UNQUOTE(JSON_EXTRACT(p.result, '$.menu.menu_id')),
                   JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.vegetable')),
                   JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.tasted_knowingly'))
            FROM household_consent_history AS c
            JOIN meal_record AS m ON m.household_id = c.household_id
            JOIN dinner_plan AS p
              ON p.household_id = m.household_id AND p.meal_date = m.meal_date
             AND p.id = JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.plan_id'))
            WHERE c.service_use AND c.product_improvement
              AND c.version = (
                  SELECT MAX(h.version) FROM household_consent_history AS h
                  WHERE h.household_id = c.household_id
              )
              AND JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.status')) = 'confirmed'
              AND JSON_UNQUOTE(JSON_EXTRACT(m.record, '$.tasted_knowingly')) IN ('true', 'false')
            """
        )
        rows = cursor.fetchall()
    return [
        {
            "household_id": household_id,
            "menu_id": menu_id,
            "vegetable": vegetable,
            "status": "confirmed",
            "tasted_knowingly": tasted == "true",
        }
        for household_id, menu_id, vegetable, tasted in rows
    ]


def enqueue_meal_photo_cleanup(
    cursor,
    *,
    job_id: str,
    household_id: str,
    image_id: str,
    crop: dict | None,
    rejected: bool = False,
) -> bool:
    raw_crop = json.dumps(crop) if crop is not None else None
    cursor.execute(
        """
        INSERT INTO meal_photo_cleanup
            (job_id, household_id, image_id, calendar_crop, created_at)
        SELECT %s, photo.household_id, photo.id, %s, UTC_TIMESTAMP(6)
        FROM household_image AS photo
        WHERE photo.id=%s AND photo.household_id=%s AND photo.image_type='plate_after'
          AND photo.status IN ('stored', 'finalizing', 'deleting')
        ON DUPLICATE KEY UPDATE calendar_crop=IF(
            photo.status='stored', COALESCE(meal_photo_cleanup.calendar_crop, %s),
            meal_photo_cleanup.calendar_crop
        )
        """,
        (job_id, raw_crop, image_id, household_id, raw_crop),
    )
    reserved = cursor.rowcount in (1, 2)
    if rejected:
        # Match the reservation even when INSERT was an idempotent no-op.
        cursor.execute(
            """
            UPDATE household_image AS photo
            JOIN meal_photo_cleanup AS queue
              ON queue.household_id=photo.household_id AND queue.image_id=photo.id
             AND queue.image_type='plate_after' AND queue.calendar_crop IS NULL
            SET photo.status='deleting', photo.updated_at=UTC_TIMESTAMP(6)
            WHERE queue.job_id=%s AND photo.household_id=%s AND photo.id=%s
              AND photo.image_type='plate_after' AND photo.status='stored'
            """,
            (job_id, household_id, image_id),
        )
        reserved = reserved or cursor.rowcount == 1
    return reserved


def save_meal_record(
    record: dict[str, Any],
    job_id: str,
    *,
    photo_cleanup: dict[str, dict | None] | None = None,
    rejected_photo_ids: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Retry transient failures, including a lost commit acknowledgement."""
    for attempt in range(1, _SAVE_ATTEMPTS):
        try:
            return _save_meal_record_once(record, job_id, photo_cleanup, rejected_photo_ids)
        except OperationalError as error:
            if not error.args or error.args[0] not in _RETRYABLE_MYSQL_CODES:
                raise
            time.sleep(0.2 * attempt)
    return _save_meal_record_once(record, job_id, photo_cleanup, rejected_photo_ids)


def _save_meal_record_once(
    record: dict[str, Any],
    job_id: str,
    photo_cleanup: dict[str, dict | None] | None,
    rejected_photo_ids: frozenset[str],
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
                            rejected=image_id in rejected_photo_ids,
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
