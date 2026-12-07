"""Preview or explicitly recover old, incomplete image storage operations."""

import argparse
import logging
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.db.connection import open_mysql
from app.tools.images.storage import photo_s3_client

logger = logging.getLogger(__name__)

_RECOVERY_ROWS = """
SELECT image.id, image.household_id, image.image_type, image.status, image.original_object_key,
       image.finalized_object_key, image.updated_at
FROM household_image AS image
WHERE image.updated_at < %s
  AND (
    image.status IN ('upload_failed', 'deleting')
    OR (image.status = 'finalizing' AND image.finalized_object_key IS NOT NULL)
  )
  AND NOT EXISTS (
    SELECT 1 FROM meal_photo_cleanup AS queue
    WHERE queue.household_id = image.household_id AND queue.image_id = image.id
  )
"""


def _recovery_action(row):
    image_id, household, image_type, status, original, finalized, _ = row
    base = f"images/{UUID(household)}/{image_type}/{UUID(image_id)}"
    if original != f"{base}/original" or (
        finalized is not None and (image_type != "plate_after" or finalized != f"{base}/calendar")
    ):
        raise ValueError("Inconsistent image object keys")
    if status == "finalizing":
        return "finalized", (original,)
    if image_type == "plate_after":
        return "deleted", (original, f"{base}/calendar")
    return "deleted", (original,)


def _recover_one(connection, cutoff, row, *, s3, bucket):
    image_id, household = row[:2]
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                _RECOVERY_ROWS + " AND image.id = %s AND image.household_id = %s FOR UPDATE",
                (cutoff, image_id, household),
            )
            current = cursor.fetchone()
            if current != row:
                connection.rollback()
                return False
            status, keys = _recovery_action(current)
            for key in keys:
                s3.delete_object(Bucket=bucket, Key=key)
            cursor.execute(
                "UPDATE household_image SET status=%s, updated_at=UTC_TIMESTAMP(6) "
                "WHERE id=%s AND household_id=%s",
                (status, image_id, household),
            )
        connection.commit()
        return True
    except Exception:
        connection.rollback()
        raise


def recover_batch(
    connection,
    *,
    cutoff,
    limit: int,
    s3=None,
    bucket: str = "",
    after: tuple[datetime, str] | None = None,
) -> dict[str, int | str]:
    if s3 is not None and not bucket.strip():
        raise ValueError("A photo bucket is required to apply recovery")
    selection = _RECOVERY_ROWS
    params = [cutoff]
    if after is not None:
        updated, image_id = after
        selection += " AND (image.updated_at > %s OR (image.updated_at = %s AND image.id > %s))"
        params.extend((updated, updated, image_id))
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            selection + " ORDER BY image.updated_at, image.id LIMIT %s", (*params, limit + 1)
        )
        rows = cursor.fetchall()
    results: Counter[str] = Counter()
    for row in rows[:limit]:
        results[row[3]] += 1
        if s3 is None:
            continue
        try:
            completed = _recover_one(connection, cutoff, row, s3=s3, bucket=bucket)
        except Exception as error:
            logger.warning(
                "Image recovery failed image_id=%s exception_type=%s",
                row[0],
                type(error).__name__,
            )
            results["failed"] += 1
        else:
            results["recovered" if completed else "changed"] += 1
    report: dict[str, int | str] = dict(results)
    if len(rows) > limit:
        last = rows[limit - 1]
        report["next_cursor"] = f"{last[-1].isoformat(timespec='microseconds')}|{last[0]}"
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--older-than-hours", type=int, required=True)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--apply-to-bucket", metavar="BUCKET")
    parser.add_argument("--after", help="next_cursor from the previous batch")
    args = parser.parse_args()
    if not 1 <= args.older_than_hours <= 8760 or not 1 <= args.limit <= 100:
        parser.error("Specify an age of 1–8760 hours and a batch size of 1–100.")
    if args.apply_to_bucket is not None:
        from os import environ

        if (
            args.apply_to_bucket != environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
            or not args.apply_to_bucket
        ):
            parser.error("The apply bucket must match ONEEAT_PHOTO_BUCKET.")
    after = None
    if args.after is not None:
        try:
            timestamp, image_id = args.after.split("|")
            updated = datetime.fromisoformat(timestamp)
            if (
                updated.tzinfo is not None
                or updated.isoformat(timespec="microseconds") != timestamp
            ):
                raise ValueError
            after = (updated, str(UUID(image_id)))
        except ValueError:
            parser.error("--after must be the next_cursor from a preceding batch.")
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=args.older_than_hours)
    with open_mysql() as connection:
        result = recover_batch(
            connection,
            cutoff=cutoff,
            limit=args.limit,
            after=after,
            s3=photo_s3_client() if args.apply_to_bucket else None,
            bucket=args.apply_to_bucket or "",
        )
    print(f"Image recovery {'applied' if args.apply_to_bucket else 'preview'}: {result}")
    return int(result.get("failed", 0) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
