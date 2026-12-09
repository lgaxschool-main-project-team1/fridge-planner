"""Persist school meals confirmed by a parent in graph C."""

import json
import time
from contextlib import closing, suppress
from hashlib import sha256
from typing import Any
from uuid import UUID

from pymysql.connections import Connection
from pymysql.err import MySQLError, OperationalError

from app.db.connection import open_mysql
from app.planning.school_meal import rows_from_confirmation

_RETRYABLE_MYSQL_CODES = frozenset({1205, 1213, 2006, 2013})
_SAVE_ATTEMPTS = 3


class SchoolMealSaveConflict(ValueError):
    """The same job ID was reused with different confirmed meals."""


def _confirmed_rows(source_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 191:
        raise ValueError("Invalid school meal source")
    if not isinstance(rows, list) or not rows:
        raise ValueError("At least one confirmed school meal is required")

    cells = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("School meal row must be an object")
        if row.get("source_id") != source_id or row.get("confirmed") is not True:
            raise ValueError("Only confirmed rows for the requested source can be saved")

        items = row.get("items")
        if not isinstance(items, list):
            raise ValueError("School meal items must be an array")

        meal = row.get("meal")
        confirmed_empty = row.get("confirmed_empty", False)
        if not isinstance(meal, str) or type(confirmed_empty) is not bool:
            raise ValueError("Invalid school meal or confirmed_empty")

        menus = []
        for item in items:
            if not isinstance(item, dict) or "menu" not in item or "allergy_numbers" not in item:
                raise ValueError("School meal item requires menu and allergy_numbers")
            menus.append({"name": item["menu"], "allergy_numbers": item["allergy_numbers"]})

        cells.append(
            {
                "date": row.get("date"),
                "meal": meal,
                "confirmed_empty": confirmed_empty,
                "menus": menus,
            }
        )

    canonical = rows_from_confirmation({"cells": cells}, source_id=source_id)
    return sorted(canonical, key=lambda row: (row["date"], row["meal"]))


def _enqueue_schedule_photo_cleanup(
    cursor, job_id: str, household_id: str, image_ids: list[str]
) -> None:
    for image_id in image_ids:
        try:
            canonical_id = str(UUID(image_id))
        except ValueError:
            # Older checkpoints can contain a rejected, non-UUID photo reference.
            continue
        cursor.execute(
            """
            INSERT INTO meal_photo_cleanup
                (job_id, household_id, image_id, image_type, created_at)
            SELECT %s, household_id, id, 'meal_schedule', UTC_TIMESTAMP(6)
            FROM household_image
            WHERE id=%s AND household_id=%s AND image_type='meal_schedule'
              AND status IN ('stored', 'upload_failed', 'deleting')
            ON DUPLICATE KEY UPDATE job_id=meal_photo_cleanup.job_id
            """,
            (job_id, canonical_id, household_id),
        )


def enqueue_schedule_photo_cleanup(job_id: str, household_id: str, image_ids: list[str]) -> None:
    """Queue cleanup at terminal unreadable, when there are no school meals to save."""
    for attempt in range(1, _SAVE_ATTEMPTS + 1):
        try:
            _enqueue_schedule_photo_cleanup_once(job_id, household_id, image_ids)
            return
        except OperationalError as error:
            if (
                not error.args
                or error.args[0] not in _RETRYABLE_MYSQL_CODES
                or attempt == _SAVE_ATTEMPTS
            ):
                raise
            time.sleep(0.2 * attempt)


def _enqueue_schedule_photo_cleanup_once(
    job_id: str, household_id: str, image_ids: list[str]
) -> None:
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        connection.begin()
        try:
            _enqueue_schedule_photo_cleanup(cursor, job_id, household_id, image_ids)
            connection.commit()
        except Exception:
            with suppress(MySQLError):
                connection.rollback()
            raise


def retry_schedule_cleanup(connection: Connection, job_id: UUID) -> None:
    """Reserve cleanup and update the terminal result together."""
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT household_id, result FROM agent_job
                WHERE id=%s AND graph='school_meal' AND status='done' AND result_status='held'
                FOR UPDATE
                """,
                (str(job_id),),
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError("No deferred schedule cleanup for this job")
            household_id, raw_result = row
            result = json.loads(raw_result)
            if (
                not isinstance(result, dict)
                or result.get("reason") != "schedule_unreadable"
                or result.get("cleanup_status") != "deferred"
            ):
                raise ValueError("No deferred schedule cleanup for this job")

            _enqueue_schedule_photo_cleanup(
                cursor, str(job_id), household_id, result["cleanup_pending_image_ids"]
            )
            cursor.execute(
                """
                UPDATE agent_job SET result=JSON_SET(result, '$.cleanup_status', 'queued')
                WHERE id=%s
                """,
                (str(job_id),),
            )
        connection.commit()
    except Exception:
        with suppress(MySQLError):
            connection.rollback()
        raise


def save_school_meals(
    source_id: str,
    rows: list[dict[str, Any]],
    job_id: str,
    *,
    cleanup_image_ids: list[str] | None = None,
) -> int:
    """Return how many rows the first save of this graph C job applied."""
    job_id = str(UUID(job_id))
    confirmed = _confirmed_rows(source_id, rows)
    payload = json.dumps(confirmed, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    payload_hash = sha256(payload.encode("utf-8")).digest()

    for attempt in range(1, _SAVE_ATTEMPTS + 1):
        try:
            return _save_school_meals_once(
                source_id, confirmed, job_id, payload_hash, cleanup_image_ids or []
            )
        except OperationalError as error:
            code = error.args[0] if error.args else None
            if code not in _RETRYABLE_MYSQL_CODES or attempt == _SAVE_ATTEMPTS:
                raise
            # Every attempt opens a fresh transaction. A committed receipt also
            # makes retry safe if the prior commit response was lost.
            time.sleep(0.2 * attempt)
    raise AssertionError("unreachable")


def _save_school_meals_once(
    source_id: str,
    confirmed: list[dict[str, Any]],
    job_id: str,
    payload_hash: bytes,
    cleanup_image_ids: list[str],
) -> int:
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        connection.begin()
        try:
            cursor.execute(
                """
                SELECT household_id, accepted_at
                FROM agent_job
                WHERE id = %s AND graph = 'school_meal'
                FOR UPDATE
                """,
                (job_id,),
            )
            job = cursor.fetchone()
            if job is None:
                raise ValueError("School meal job not found")
            household_id, accepted_at = job

            cursor.execute(
                "SELECT payload_hash, applied_count FROM school_meal_save WHERE job_id = %s",
                (job_id,),
            )
            saved = cursor.fetchone()
            if saved is not None:
                if saved[0] != payload_hash:
                    raise SchoolMealSaveConflict("School meal job payload changed")
                _enqueue_schedule_photo_cleanup(cursor, job_id, household_id, cleanup_image_ids)
                connection.commit()
                return saved[1]

            if accepted_at is None:
                raise ValueError("School meal job has no accepted confirmation time")

            # Assign confirmed_at last so every field compares against the previous time.
            cursor.executemany(
                """
                INSERT INTO school_meal (
                    household_id, source_id, meal_date, meal, items,
                    confirmed_empty, confirming_job_id, confirmed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s) AS incoming
                ON DUPLICATE KEY UPDATE
                    items = IF(incoming.confirmed_at > school_meal.confirmed_at,
                               incoming.items, school_meal.items),
                    confirmed_empty = IF(incoming.confirmed_at > school_meal.confirmed_at,
                                         incoming.confirmed_empty, school_meal.confirmed_empty),
                    confirming_job_id = IF(incoming.confirmed_at > school_meal.confirmed_at,
                                           incoming.confirming_job_id,
                                           school_meal.confirming_job_id),
                    confirmed_at = GREATEST(school_meal.confirmed_at, incoming.confirmed_at)
                """,
                [
                    (
                        household_id,
                        source_id,
                        row["date"],
                        row["meal"],
                        json.dumps(row["items"], ensure_ascii=False),
                        row.get("confirmed_empty", False),
                        job_id,
                        accepted_at,
                    )
                    for row in confirmed
                ],
            )
            # The upsert holds the affected rows until the receipt is committed.
            cursor.execute(
                """
                SELECT COUNT(*) FROM school_meal
                WHERE household_id = %s AND source_id = %s AND confirming_job_id = %s
                """,
                (household_id, source_id, job_id),
            )
            (applied_count,) = cursor.fetchone()
            cursor.execute(
                """
                INSERT INTO school_meal_save (job_id, payload_hash, applied_count, saved_at)
                VALUES (%s, %s, %s, UTC_TIMESTAMP(6))
                """,
                (job_id, payload_hash, applied_count),
            )
            _enqueue_schedule_photo_cleanup(cursor, job_id, household_id, cleanup_image_ids)
            connection.commit()
            return applied_count
        except Exception:
            with suppress(MySQLError):
                connection.rollback()
            raise
