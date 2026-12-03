"""Inspect and clean up private photos for graph C."""

import logging
import os
from contextlib import closing
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.consents import read_current_consent
from app.db.households.images import (
    begin_schedule_image_deletion,
    finish_image_deletion,
    read_stored_schedule_key,
)
from app.tools.errors import VisionUnavailable
from app.tools.images.storage import photo_s3_client
from app.tools.images.validation import (
    MAX_IMAGE_BYTES,
    ImageInspectionUnavailable,
    ImageRejected,
    inspect_image,
)
from app.tools.schedule_vision import recognize_schedule
from app.tools.vision_response import read_vision_key

logger = logging.getLogger(__name__)


class SchedulePhotoTools:
    def __init__(self, household_id: str):
        self.household_id = UUID(household_id)
        self.bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        self.model = os.environ.get("ONEEAT_SCHEDULE_VISION_MODEL", "").strip()
        self.policy_version = os.environ.get("ONEEAT_SCHEDULE_VISION_POLICY_VERSION", "").strip()
        self.api_key = read_vision_key(os.environ.get("ONEEAT_FRIDGE_VISION_KEY_FILE", ""))
        self._checked: tuple[str, str, bytes] | None = None

    def _configured(self) -> bool:
        return all((self.bucket, self.model, self.policy_version, self.api_key))

    def check(self, image_id: str) -> dict:
        """Check a stored schedule photo with the same policy as the upload API."""
        self._checked = None
        if not self.bucket:
            return {"ok": False, "issues": ["schedule_unreadable"]}
        try:
            image_uuid = UUID(image_id)
        except ValueError:
            return {"ok": False, "issues": ["photo_unavailable"]}
        try:
            with open_mysql() as connection:
                key = read_stored_schedule_key(
                    connection, household_id=self.household_id, image_id=image_uuid
                )
            if key is None:
                return {"ok": False, "issues": ["photo_unavailable"]}

            storage = photo_s3_client()
            with closing(storage.get_object(Bucket=self.bucket, Key=key)["Body"]) as body:
                jpeg = inspect_image(body.read(MAX_IMAGE_BYTES + 1), document=True)
        except ImageRejected as error:
            return {"ok": False, "issues": [error.code.lower()]}
        except (
            MySQLError,
            OSError,
            KeyError,
            BotoCoreError,
            ClientError,
            ImageInspectionUnavailable,
        ):
            logger.warning("Schedule photo inspection unavailable")
            return {"ok": False, "issues": ["schedule_unreadable"]}

        self._checked = (image_id, key, jpeg)
        return {"ok": True, "issues": []}

    def _can_send(self, image_id: str, key: str) -> bool:
        try:
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                consent = read_current_consent(cursor, str(self.household_id))
                return (
                    consent.choices.service_use
                    and consent.policy_version == self.policy_version
                    and read_stored_schedule_key(
                        connection, household_id=self.household_id, image_id=UUID(image_id)
                    )
                    == key
                )
        except (MySQLError, OSError, ValueError, KeyError):
            logger.warning("Schedule Vision consent or image lookup failed")
            return False

    def recognize(self, image_id: str) -> dict:
        checked, self._checked = self._checked, None
        if not self._configured():
            raise ValueError("Schedule Vision is not configured")
        if checked is None or checked[0] != image_id:
            raise ValueError("Schedule photo did not pass the required checks")
        _, key, jpeg = checked
        try:
            return recognize_schedule(
                jpeg,
                model=self.model,
                api_key=self.api_key,
                can_send=lambda: self._can_send(image_id, key),
            )
        except VisionUnavailable:
            # Graph C treats ValueError as an unavailable transcription and offers a retake.
            raise ValueError("Schedule Vision is unavailable") from None

    def delete(self, image_id: str) -> dict[str, bool]:
        if not self._configured():
            return {"deleted": False}
        return delete_schedule_image(
            image_id, household_id=self.household_id, s3=photo_s3_client(), bucket=self.bucket
        )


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
