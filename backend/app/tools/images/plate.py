"""Finalize a plate photo using normalized bounds from the plate Vision contract."""

from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from math import ceil, floor, isfinite
from uuid import UUID

from botocore.exceptions import ClientError
from PIL import Image

from app.db.connection import open_mysql
from app.tools.images.validation import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class CalendarCrop:
    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        values = (self.x, self.y, self.width, self.height)
        if (
            not all(
                type(value) in (int, float) and 0 <= value <= 1 and isfinite(value)
                for value in values
            )
            or self.width == 0
            or self.height == 0
            or self.x + self.width > 1
            or self.y + self.height > 1
        ):
            raise ValueError("Invalid normalized plate crop")


class PlateCropTooSmall(ValueError):
    """The requested region contains no full pixel."""


def crop_plate_image(content: bytes, crop: CalendarCrop) -> bytes:
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError("Plate image exceeds the upload size limit")
    with Image.open(BytesIO(content)) as image:
        width, height = image.size
        if image.format != "JPEG" or width * height > MAX_IMAGE_PIXELS:
            raise ValueError("Invalid stored plate image")
        box = (
            ceil(crop.x * width),
            ceil(crop.y * height),
            floor((crop.x + crop.width) * width),
            floor((crop.y + crop.height) * height),
        )
        if box[0] >= box[2] or box[1] >= box[3]:
            raise PlateCropTooSmall("Plate crop does not contain a full pixel")
        cropped = image.crop(box).convert("RGB")
        cropped.thumbnail((1024, 1024))
        output = BytesIO()
        cropped.save(output, format="JPEG", quality=90)
        return output.getvalue()


def _store_calendar_photo(
    s3, bucket: str, original: str, calendar: str, crop: CalendarCrop
) -> None:
    with closing(s3.get_object(Bucket=bucket, Key=original)["Body"]) as body:
        calendar_image = crop_plate_image(body.read(MAX_IMAGE_BYTES + 1), crop)
    try:
        s3.put_object(
            Bucket=bucket,
            Key=calendar,
            Body=calendar_image,
            ContentType="image/jpeg",
            CacheControl="private, no-store",
            IfNoneMatch="*",
        )
    except ClientError as error:
        if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
            raise


def _lock_plate(cursor, household: str, image_id: str):
    cursor.execute(
        """
        SELECT status, original_object_key, finalized_object_key
        FROM household_image
        WHERE household_id = %s AND id = %s AND image_type = 'plate_after'
        FOR UPDATE
        """,
        (household, image_id),
    )
    row = cursor.fetchone()
    if row is None or row[0] not in ("finalizing", "finalized", "deleting", "deleted"):
        raise ValueError("Plate image is unavailable for finalization")
    return row


def finalize_plate_image(
    image_id: str, *, household_id: UUID, crop: CalendarCrop | None, s3, bucket: str
) -> dict[str, str]:
    """Call after saving the meal record, with its household and validated Vision crop."""
    image_id = str(UUID(image_id))
    household = str(household_id)
    calendar_key = f"images/{household}/plate_after/{image_id}/calendar"
    if not bucket.strip():
        raise ValueError("Photo bucket is required")

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        # Commit the transition first so downloads stay blocked even after a crash.
        cursor.execute(
            """
            UPDATE household_image SET status = 'finalizing', updated_at = UTC_TIMESTAMP(6)
            WHERE household_id = %s AND id = %s AND image_type = 'plate_after'
                AND status = 'stored'
            """,
            (household, image_id),
        )
        connection.begin()
        try:
            status, original, calendar = _lock_plate(cursor, household, image_id)
            if status == "finalizing" and calendar is None and crop is not None:
                try:
                    _store_calendar_photo(s3, bucket, original, calendar_key, crop)
                except PlateCropTooSmall:
                    # Persist the no-crop decision before touching the original.
                    cursor.execute(
                        """
                        UPDATE household_image
                        SET status = 'deleting', updated_at = UTC_TIMESTAMP(6)
                        WHERE household_id = %s AND id = %s
                        """,
                        (household, image_id),
                    )
                else:
                    cursor.execute(
                        """
                        UPDATE household_image
                        SET finalized_object_key = %s, updated_at = UTC_TIMESTAMP(6)
                        WHERE household_id = %s AND id = %s
                        """,
                        (calendar_key, household, image_id),
                    )
            connection.commit()
        except Exception:
            connection.rollback()
            raise

        # Persist the derivative before deleting the original so retries can skip the crop.
        connection.begin()
        try:
            status, original, calendar = _lock_plate(cursor, household, image_id)
            if status == "finalizing" or (status == "deleting" and calendar is None):
                previous_status = status
                if calendar is None:
                    if crop is not None and previous_status == "finalizing":
                        raise RuntimeError("Calendar photo was not recorded")
                    # A prior write can have succeeded before its database commit failed.
                    s3.delete_object(Bucket=bucket, Key=calendar_key)
                status = "finalized" if calendar else "deleted"
                s3.delete_object(Bucket=bucket, Key=original)
                cursor.execute(
                    """
                    UPDATE household_image SET status = %s, updated_at = UTC_TIMESTAMP(6)
                    WHERE household_id = %s AND id = %s AND status = %s
                    """,
                    (status, household, image_id, previous_status),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    return {"image_id": image_id, "status": status}
