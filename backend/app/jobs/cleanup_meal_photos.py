"""Process queued meal photo cleanup, retaining incomplete requests for retry."""

import argparse
import json
import logging
import os
from contextlib import closing
from uuid import UUID

from pymysql.connections import Connection

from app.db.connection import open_mysql
from app.db.school_meals import enqueue_schedule_photo_cleanup
from app.graphs.graph_b import valid_calendar_crop
from app.tools.images.plate import CalendarCrop, finalize_plate_image
from app.tools.images.schedule import delete_schedule_image
from app.tools.images.storage import photo_s3_client

logger = logging.getLogger(__name__)

_PENDING = """
SELECT job_id, household_id, image_id, calendar_crop, image_type
FROM meal_photo_cleanup
WHERE available_at <= UTC_TIMESTAMP(6)
ORDER BY available_at, job_id, image_id
LIMIT %s
"""

_DEFER = """
UPDATE meal_photo_cleanup SET next_attempt_at=UTC_TIMESTAMP(6)+INTERVAL 10 MINUTE
WHERE job_id=%s AND household_id=%s AND image_id=%s
"""

_REMOVE = """
DELETE FROM meal_photo_cleanup WHERE job_id=%s AND household_id=%s AND image_id=%s
"""


def cleanup_meal_photos(
    connection: Connection, *, s3, bucket: str, limit: int = 50
) -> tuple[int, int]:
    if not bucket.strip():
        raise ValueError("Photo bucket is required")
    if not 1 <= limit <= 500:
        raise ValueError("Batch size must be between 1 and 500")
    with closing(connection.cursor()) as cursor:
        cursor.execute(_PENDING, (limit,))
        rows = cursor.fetchall()

        completed = pending = 0
        for job_id, household_id, image_id, raw_crop, image_type in rows:
            identity = (job_id, household_id, image_id)
            try:
                if image_type == "meal_schedule":
                    terminal = delete_schedule_image(
                        image_id, household_id=UUID(household_id), s3=s3, bucket=bucket
                    )["deleted"]
                else:
                    bounds = (
                        valid_calendar_crop(json.loads(raw_crop)) if raw_crop is not None else None
                    )
                    if raw_crop is not None and bounds is None:
                        logger.warning("Invalid meal photo crop job_id=%s", job_id)
                    result = finalize_plate_image(
                        image_id,
                        household_id=UUID(household_id),
                        crop=CalendarCrop(**bounds) if bounds is not None else None,
                        s3=s3,
                        bucket=bucket,
                    )
                    terminal = result["status"] in {"finalized", "deleted"}
                    if not terminal:
                        logger.warning(
                            "Meal photo cleanup waiting job_id=%s status=%s",
                            job_id,
                            result["status"],
                        )
            except Exception as error:
                terminal = False
                logger.warning(
                    "Meal photo cleanup failed job_id=%s exception_type=%s",
                    job_id,
                    type(error).__name__,
                )

            cursor.execute(_REMOVE if terminal else _DEFER, identity)
            if terminal:
                completed += cursor.rowcount
            else:
                pending += cursor.rowcount
            connection.commit()

    return completed, pending


def retry_schedule_cleanup(connection: Connection, job_id: UUID) -> None:
    """Requeue a terminal unreadable job whose original reservation did not complete."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT household_id, result FROM agent_job
            WHERE id=%s AND graph='school_meal' AND status='done' AND result_status='held'
            """,
            (str(job_id),),
        )
        row = cursor.fetchone()
    if row is None:
        raise ValueError("No deferred schedule cleanup for this job")
    household_id, raw_result = row
    result = json.loads(raw_result)
    if result.get("reason") != "schedule_unreadable" or result.get("cleanup_status") != "deferred":
        raise ValueError("No deferred schedule cleanup for this job")
    enqueue_schedule_photo_cleanup(str(job_id), household_id, result["cleanup_pending_image_ids"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit",
        type=int,
        choices=range(1, 501),
        metavar="1..500",
        default=50,
        help="maximum number of requests attempted, including failures",
    )
    parser.add_argument("--retry-schedule-job", type=UUID, metavar="JOB_ID")
    options = parser.parse_args()
    if options.retry_schedule_job is not None:
        try:
            with open_mysql() as connection:
                retry_schedule_cleanup(connection, options.retry_schedule_job)
        except ValueError as error:
            parser.error(str(error))
        print("Schedule cleanup reservation checked.")
        return 0
    bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
    if not bucket:
        parser.error("ONEEAT_PHOTO_BUCKET is required")
    with open_mysql() as connection:
        completed, pending = cleanup_meal_photos(
            connection, s3=photo_s3_client(), bucket=bucket, limit=options.limit
        )
    print(f"Meal photo cleanup: completed={completed} pending={pending}")
    return int(pending > 0)


if __name__ == "__main__":
    raise SystemExit(main())
