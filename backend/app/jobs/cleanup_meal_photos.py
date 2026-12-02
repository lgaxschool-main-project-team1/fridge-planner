"""Process queued meal photo cleanup, retaining incomplete requests for retry."""

import argparse
import json
import logging
import os
from contextlib import closing
from uuid import UUID

from pymysql.connections import Connection

from app.db.connection import open_mysql
from app.graphs.graph_b import valid_calendar_crop
from app.tools.images.plate import CalendarCrop, finalize_plate_image
from app.tools.images.storage import photo_s3_client

logger = logging.getLogger(__name__)

_PENDING = """
SELECT job_id, household_id, image_id, calendar_crop, created_at
FROM meal_photo_cleanup
WHERE created_at <= %s
  AND (%s IS NULL OR created_at > %s OR (created_at = %s AND job_id > %s))
ORDER BY created_at, job_id
LIMIT %s
"""


def cleanup_meal_photos(
    connection: Connection, *, s3, bucket: str, limit: int = 50
) -> tuple[int, int]:
    if not bucket.strip():
        raise ValueError("Photo bucket is required")
    if not 1 <= limit <= 500:
        raise ValueError("Batch size must be between 1 and 500")
    with closing(connection.cursor()) as cursor:
        cursor.execute("SELECT UTC_TIMESTAMP(6)")
        (cutoff,) = cursor.fetchone()

    completed = pending = 0
    last_created = last_id = None
    while completed < limit:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                _PENDING,
                (cutoff, last_created, last_created, last_created, last_id, limit - completed),
            )
            rows = cursor.fetchall()
        if not rows:
            break

        for job_id, household_id, image_id, raw_crop, last_created in rows:
            last_id = job_id
            try:
                bounds = valid_calendar_crop(json.loads(raw_crop)) if raw_crop is not None else None
                result = finalize_plate_image(
                    image_id,
                    household_id=UUID(household_id),
                    crop=CalendarCrop(**bounds) if bounds is not None else None,
                    s3=s3,
                    bucket=bucket,
                )
                if result["status"] not in {"finalized", "deleted"}:
                    pending += 1
                    logger.warning(
                        "Meal photo cleanup waiting job_id=%s status=%s", job_id, result["status"]
                    )
                    continue
            except Exception as error:
                pending += 1
                logger.warning(
                    "Meal photo cleanup failed job_id=%s exception_type=%s",
                    job_id,
                    type(error).__name__,
                )
                continue

            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """
                    DELETE FROM meal_photo_cleanup
                    WHERE job_id=%s AND household_id=%s AND image_id=%s
                    """,
                    (job_id, household_id, image_id),
                )
                completed += cursor.rowcount
            connection.commit()

    return completed, pending


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, choices=range(1, 501), metavar="1..500", default=50)
    options = parser.parse_args()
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
