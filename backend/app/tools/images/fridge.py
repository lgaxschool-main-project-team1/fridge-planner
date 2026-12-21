"""Prepare a private household fridge photo for an authorized Vision request."""

import logging
import os
from contextlib import closing
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from pymysql.err import MySQLError

from app.db.connection import open_mysql
from app.db.households.consents import read_current_consent
from app.db.households.images import read_stored_fridge_key
from app.tools.errors import VisionUnavailable
from app.tools.fridge_scan import list_fridge_ingredients
from app.tools.fridge_vision import recognize_fridge
from app.tools.images.storage import photo_s3_client
from app.tools.images.validation import (
    FRIDGE_FACE_SCORE_THRESHOLD,
    MAX_IMAGE_BYTES,
    ImageInspectionUnavailable,
    ImageRejected,
    inspect_image,
)
from app.tools.vision_response import read_vision_key

logger = logging.getLogger(__name__)


class FridgePhotoTools:
    def __init__(self, household_id: str):
        self.household_id = UUID(household_id)
        self.model = os.environ.get("ONEEAT_FRIDGE_VISION_MODEL", "").strip()
        self.policy_version = os.environ.get("ONEEAT_FRIDGE_VISION_POLICY_VERSION", "").strip()
        self.bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        self.api_key = read_vision_key(os.environ.get("ONEEAT_FRIDGE_VISION_KEY_FILE", ""))
        self._checked: tuple[str, str, bytes] | None = None

    def _authorized_key(self, image_id: str) -> str | None:
        try:
            image_uuid = UUID(image_id)
        except ValueError:
            return None
        try:
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                consent = read_current_consent(cursor, str(self.household_id))
                if not consent.choices.service_use or consent.policy_version != self.policy_version:
                    logger.info("Fridge Vision disabled without current photo transfer consent")
                    raise VisionUnavailable("Fridge Vision requires current photo transfer consent")
                return read_stored_fridge_key(
                    connection, household_id=self.household_id, image_id=image_uuid
                )
        except (MySQLError, OSError, ValueError, KeyError):
            logger.warning("Fridge Vision photo authorization lookup failed")
            raise VisionUnavailable("Fridge Vision photo authorization is unavailable") from None

    def check_photo_quality(self, image_id: str) -> dict:
        self._checked = None
        if not all((self.model, self.policy_version, self.bucket, self.api_key)):
            return {"ok": False, "reason": "vision_unavailable"}
        try:
            key = self._authorized_key(image_id)
        except VisionUnavailable:
            return {"ok": False, "reason": "vision_unavailable"}
        if key is None:
            return {"ok": False, "reason": "photo_unavailable"}
        try:
            body = photo_s3_client().get_object(Bucket=self.bucket, Key=key)["Body"]
            with closing(body):
                content = body.read(MAX_IMAGE_BYTES + 1)
            jpeg = inspect_image(content, face_score_threshold=FRIDGE_FACE_SCORE_THRESHOLD)
        except ImageRejected as error:
            return {"ok": False, "reason": error.code.lower()}
        except (BotoCoreError, ClientError, OSError, ImageInspectionUnavailable):
            return {"ok": False, "reason": "photo_unavailable"}

        self._checked = (image_id, key, jpeg)
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id: str, required: list[dict]) -> dict:
        checked, self._checked = self._checked, None
        if checked is None or checked[0] != image_id:
            raise VisionUnavailable("Fridge photo did not pass the required checks")
        _, key, jpeg = checked
        return recognize_fridge(
            jpeg,
            required,
            model=self.model,
            api_key=self.api_key,
            can_send=lambda: self._authorized_key(image_id) == key,
        )

    def list_visible_ingredients(self, image_id: str) -> dict:
        """Stock registration (#329): names visible in a photo that passed the checks."""
        checked, self._checked = self._checked, None
        if checked is None or checked[0] != image_id:
            raise VisionUnavailable("Fridge photo did not pass the required checks")
        _, key, jpeg = checked
        return list_fridge_ingredients(
            jpeg,
            model=self.model,
            api_key=self.api_key,
            can_send=lambda: self._authorized_key(image_id) == key,
        )
