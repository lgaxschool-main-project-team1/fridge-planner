"""Prepare and clean up a private plate image for one meal-record job."""

import logging
import os
from contextlib import closing
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.consents import read_current_consent
from app.db.households.images import read_stored_plate_key
from app.tools.errors import VisionUnavailable
from app.tools.images.plate import CalendarCrop, finalize_plate_image
from app.tools.images.storage import photo_s3_client
from app.tools.images.validation import (
    MAX_IMAGE_BYTES,
    ImageInspectionUnavailable,
    ImageRejected,
    inspect_image,
)
from app.tools.plate_vision import recognize_plate
from app.tools.vision_response import read_vision_key

logger = logging.getLogger(__name__)


class PlatePhotoTools:
    def __init__(self, household_id: str, vegetable: str | None):
        self.household_id = UUID(household_id)
        self.vegetable = vegetable
        self.model = os.environ.get("ONEEAT_FRIDGE_VISION_MODEL", "").strip()
        self.policy_version = os.environ.get("ONEEAT_PLATE_VISION_POLICY_VERSION", "").strip()
        self.bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        self.api_key = read_vision_key(os.environ.get("ONEEAT_FRIDGE_VISION_KEY_FILE", ""))
        self._checked: tuple[str, str, bytes] | None = None
        self._rejected: str | None = None

    def check_plate_photo(self, image_id: str) -> dict:
        self._checked = None
        self._rejected = None
        if not self.bucket:
            raise PermissionError("Plate photo bucket is unavailable")
        try:
            image_uuid = UUID(image_id)
        except ValueError:
            raise PermissionError("Plate photo identifier is invalid") from None
        try:
            with open_mysql() as connection:
                key = read_stored_plate_key(
                    connection, household_id=self.household_id, image_id=image_uuid
                )
        except (MySQLError, OSError, ValueError, KeyError):
            logger.warning("Plate photo lookup failed")
            # The cleanup insert must independently match the household and image type.
            return self._reject(image_id, "check_failed")
        if key is None:
            raise PermissionError("Plate photo is not available for this household")
        try:
            with closing(photo_s3_client().get_object(Bucket=self.bucket, Key=key)["Body"]) as body:
                jpeg = inspect_image(body.read(MAX_IMAGE_BYTES + 1))
        except ImageRejected as error:
            return self._reject(image_id, error.code.lower())
        except (OSError, KeyError, BotoCoreError, ClientError, ImageInspectionUnavailable):
            logger.warning("Plate photo could not be inspected")
            return self._reject(image_id, "check_failed")

        self._checked = (image_id, key, jpeg)
        return {"ok": True, "issues": [], "face_detected": False}

    def _reject(self, image_id: str, issue: str) -> dict:
        self._rejected = image_id
        return {"ok": False, "issues": [issue], "face_detected": issue == "face_detected"}

    def _can_send(self, image_id: str, key: str) -> bool:
        try:
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                consent = read_current_consent(cursor, str(self.household_id))
                return (
                    consent.choices.service_use
                    and consent.policy_version == self.policy_version
                    and read_stored_plate_key(
                        connection, household_id=self.household_id, image_id=UUID(image_id)
                    )
                    == key
                )
        except (MySQLError, OSError, ValueError, KeyError):
            logger.warning("Plate Vision consent or image lookup failed")
            return False

    def read_plate_state(self, image_id: str) -> dict:
        checked, self._checked = self._checked, None
        if checked is None or checked[0] != image_id:
            raise VisionUnavailable("Plate photo did not pass the required checks")
        if not all((self.model, self.policy_version, self.api_key)):
            raise VisionUnavailable("Plate Vision is disabled")
        _, key, jpeg = checked
        return recognize_plate(
            jpeg,
            self.vegetable,
            model=self.model,
            api_key=self.api_key,
            can_send=lambda: self._can_send(image_id, key),
        )

    def finalize(self, image_id: str, crop: dict | None) -> dict:
        return finalize_plate_image(
            image_id,
            household_id=self.household_id,
            crop=CalendarCrop(**crop) if crop is not None else None,
            s3=photo_s3_client(),
            bucket=self.bucket,
        )

    def require_rejected(self, image_id: str) -> None:
        if image_id != self._rejected:
            raise PermissionError("Plate photo was not rejected by inspection")
