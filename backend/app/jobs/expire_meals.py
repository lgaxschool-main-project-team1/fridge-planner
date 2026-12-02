"""Close overdue meal-record waits in bounded, independently committed batches."""

import argparse
import json
import logging
from contextlib import closing, suppress
from typing import Any

from pymysql.connections import Connection
from pymysql.err import MySQLError

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql
from app.db.meal_records import write_meal_record
from app.graphs.graph_b import deadline_record, meal_record_input, meal_record_result

logger = logging.getLogger(__name__)

_DUE_MEALS = """
SELECT id, household_id, version, pending_type, request_payload, deadline_at
FROM agent_job
WHERE graph='meal_record' AND status='waiting' AND deadline_at <= %s
  AND pending_type IN ('confirm_meal', 'submit_plate_image', 'confirm_taste')
  AND (%s IS NULL OR deadline_at > %s OR (deadline_at = %s AND id > %s))
ORDER BY deadline_at, id
LIMIT %s
"""


def _checkpoint_values(job_id: str) -> dict[str, Any]:
    with open_mysql_checkpointer() as saver:
        checkpoint = saver.get_tuple({"configurable": {"thread_id": job_id}})
    if checkpoint is None:
        raise ValueError("Meal response checkpoint is missing")
    return dict(checkpoint.checkpoint["channel_values"])


def expire_waiting_meal(connection: Connection, row: tuple) -> bool:
    job_id, household_id, version, pending_type, request_json = row
    before_meal = pending_type == "confirm_meal"
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                UPDATE agent_job
                SET status=%s, version=version+1, pending_type=NULL, pending_payload=NULL,
                    updated_at=UTC_TIMESTAMP(6), completed_at=UTC_TIMESTAMP(6)
                WHERE id=%s AND household_id=%s AND graph='meal_record' AND status='waiting'
                  AND version=%s AND pending_type=%s AND deadline_at <= UTC_TIMESTAMP(6)
                """,
                ("expired" if before_meal else "done", job_id, household_id, version, pending_type),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                return False

            request = json.loads(request_json)
            if before_meal:
                record = meal_record_input({**request, "household_id": household_id, "ate": None})
                write_meal_record(connection, record, job_id, replace="never")
            else:
                values = _checkpoint_values(job_id)
                output = deadline_record(pending_type, values)
                record = output["record"]
                if (
                    record["household_id"] != household_id
                    or record["child_id"] != request["child_id"]
                    or record["plan_id"] != request["plan"]["plan_id"]
                    or record["date"] != request["meal_date"]
                ):
                    raise ValueError("Meal checkpoint does not match the stored job")

                saved, preserved = write_meal_record(
                    connection, record, job_id, replace="unconfirmed"
                )
                if image_id := output["plate_image_id"]:
                    crop = output["calendar_crop"]
                    cursor.execute(
                        """
                        INSERT INTO meal_photo_cleanup
                            (job_id, household_id, image_id, calendar_crop, created_at)
                        SELECT %s, household_id, id, %s, UTC_TIMESTAMP(6)
                        FROM household_image
                        WHERE id=%s AND household_id=%s AND image_type='plate_after'
                          AND status IN ('stored', 'finalizing', 'deleting')
                        """,
                        (
                            job_id,
                            json.dumps(crop) if crop is not None else None,
                            image_id,
                            household_id,
                        ),
                    )
                result = meal_record_result(saved, None, None, deadline_passed=True)
                if preserved:
                    result["record_preserved"] = True
                cursor.execute(
                    "UPDATE agent_job SET result_status='approved', result=%s WHERE id=%s",
                    (json.dumps(result, allow_nan=False), job_id),
                )
        connection.commit()
        return True
    except Exception:
        with suppress(MySQLError):
            connection.rollback()
        raise


def expire_due_meals(connection: Connection, *, limit: int = 50) -> tuple[int, int]:
    if not 1 <= limit <= 500:
        raise ValueError("Batch size must be between 1 and 500")
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT UTC_TIMESTAMP(6)")
        (cutoff,) = cursor.fetchone()

    expired = failed = 0
    last_deadline = last_id = None
    while expired < limit:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                _DUE_MEALS,
                (cutoff, last_deadline, last_deadline, last_deadline, last_id, limit - expired),
            )
            rows = cursor.fetchall()
        if not rows:
            break

        for *row, last_deadline in rows:
            last_id = row[0]
            try:
                expired += expire_waiting_meal(connection, tuple(row))
            except Exception as error:
                failed += 1
                logger.warning(
                    "Meal expiry failed job_id=%s exception_type=%s", last_id, type(error).__name__
                )
    return expired, failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=range(1, 501), metavar="1..500", default=50)
    options = parser.parse_args()
    with open_mysql() as connection:
        expired, failed = expire_due_meals(connection, limit=options.limit)
    print(f"Meal expiry: closed={expired} failed={failed}")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
