"""Delete the original photo after graph C finishes the photo workflow."""

from uuid import UUID

from app.db.connection import open_mysql
from app.db.households.images import begin_schedule_image_deletion, finish_image_deletion


def delete_schedule_image(image_id: str, *, household_id: UUID, s3, bucket: str) -> dict[str, bool]:
    """Delete one schedule photo after save or terminal unreadable; safe to retry."""
    image_uuid = UUID(image_id)
    if not bucket.strip():
        raise ValueError("Photo bucket is required")

    with open_mysql() as connection:
        key = begin_schedule_image_deletion(
            connection, household_id=household_id, image_id=image_uuid
        )
    if key is not None:
        s3.delete_object(Bucket=bucket, Key=key)
        with open_mysql() as connection:
            finish_image_deletion(connection, household_id=household_id, image_id=image_uuid)
    return {"deleted": True}
