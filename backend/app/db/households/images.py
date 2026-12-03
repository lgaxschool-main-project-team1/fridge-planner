import json
from contextlib import closing
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from pymysql.connections import Connection

from app.db.idempotency import claim_request_key, save_request_result

ImageType = Literal["fridge", "plate_after", "meal_schedule"]
ImageStatus = Literal[
    "uploading", "upload_failed", "stored", "finalizing", "finalized", "deleting", "deleted"
]
_UPLOAD_PATH = "/v1/households/{hid}/images"
_ACTIVE_MEMBERSHIP = """
SELECT role FROM household_membership
WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
"""


class ImageHouseholdNotFound(Exception):
    """The household is missing or the caller has no active membership."""


class ImageUploadForbidden(Exception):
    """The caller cannot upload this kind of image."""


class ImageUploadKeyConflict(Exception):
    """The request key has already been used with different input."""


@dataclass(frozen=True)
class ImageUploadReservation:
    image_id: str
    status: str
    object_key: str | None = None


def _require_upload_role(membership: tuple | None, image_type: ImageType) -> None:
    if membership is None:
        raise ImageHouseholdNotFound
    if membership[0] != "parent" and image_type != "plate_after":
        raise ImageUploadForbidden


def check_image_upload_permission(
    connection: Connection,
    *,
    household_id: UUID,
    user_id: str,
    image_type: ImageType,
) -> None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(_ACTIVE_MEMBERSHIP, (str(household_id), user_id))
        _require_upload_role(cursor.fetchone(), image_type)


_IMAGE_FOR_ACTIVE_MEMBER = """
FROM household_image AS image
JOIN household_membership AS membership ON membership.household_id = image.household_id
WHERE image.household_id = %s AND image.id = %s
    AND membership.user_id = %s AND membership.revoked_at IS NULL
"""


def read_image_status(
    connection: Connection,
    *,
    household_id: UUID,
    image_id: UUID,
    user_id: str,
) -> tuple[ImageType, ImageStatus] | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT image.image_type, image.status " + _IMAGE_FOR_ACTIVE_MEMBER,
            (str(household_id), str(image_id), user_id),
        )
        return cursor.fetchone()


def read_image_content_key(
    connection: Connection,
    *,
    household_id: UUID,
    image_id: UUID,
    user_id: str,
) -> str | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT CASE image.status
                WHEN 'stored' THEN image.original_object_key
                WHEN 'finalized' THEN image.finalized_object_key
            END
            """
            + _IMAGE_FOR_ACTIVE_MEMBER
            + " AND image.status IN ('stored', 'finalized')",
            (str(household_id), str(image_id), user_id),
        )
        row = cursor.fetchone()
        return row[0] if row else None


def read_stored_fridge_key(
    connection: Connection, *, household_id: UUID, image_id: UUID
) -> str | None:
    """Resolve a fridge photo for the household of an already-authorized job."""
    return _read_stored_original_key(connection, household_id, image_id, "fridge")


def read_stored_plate_key(
    connection: Connection, *, household_id: UUID, image_id: UUID
) -> str | None:
    """Resolve a plate photo for the household of an already-authorized job."""
    return _read_stored_original_key(connection, household_id, image_id, "plate_after")


def read_stored_schedule_key(
    connection: Connection, *, household_id: UUID, image_id: UUID
) -> str | None:
    """Resolve a stored schedule photo for the household of an authorized job."""
    return _read_stored_original_key(connection, household_id, image_id, "meal_schedule")


def _read_stored_original_key(
    connection: Connection, household_id: UUID, image_id: UUID, image_type: ImageType
) -> str | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT original_object_key FROM household_image
            WHERE household_id = %s AND id = %s AND image_type = %s AND status = 'stored'
            """,
            (str(household_id), str(image_id), image_type),
        )
        row = cursor.fetchone()
    return row[0] if row else None


def reserve_image_upload(
    connection: Connection,
    *,
    household_id: UUID,
    user_id: str,
    image_type: ImageType,
    request_key: UUID,
    request_hash: bytes,
) -> ImageUploadReservation:
    household = str(household_id)
    key_scope = (user_id, household, _UPLOAD_PATH, str(request_key))

    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(_ACTIVE_MEMBERSHIP + "FOR SHARE", (household, user_id))
            _require_upload_role(cursor.fetchone(), image_type)

            stored_hash, result = claim_request_key(cursor, key_scope, request_hash)
            if stored_hash != request_hash:
                raise ImageUploadKeyConflict

            if result is not None:
                image_id = json.loads(result)["image_id"]
                cursor.execute(
                    """
                    SELECT status, original_object_key FROM household_image
                    WHERE household_id = %s AND id = %s
                    FOR UPDATE
                    """,
                    (household, image_id),
                )
                row = cursor.fetchone()
                if row is None:
                    raise RuntimeError("Upload reservation is missing its image row")
                status, object_key = row
                if status == "upload_failed":
                    cursor.execute(
                        """
                        UPDATE household_image
                        SET status = 'uploading', updated_at = UTC_TIMESTAMP(6)
                        WHERE household_id = %s AND id = %s AND status = 'upload_failed'
                        """,
                        (household, image_id),
                    )
                    reservation = ImageUploadReservation(image_id, "uploading", object_key)
                else:
                    reservation = ImageUploadReservation(image_id, status)
            else:
                image_id = str(uuid4())
                object_key = f"images/{household}/{image_type}/{image_id}/original"
                cursor.execute(
                    """
                    INSERT INTO household_image (
                        id, household_id, uploaded_by, image_type, status,
                        original_object_key, created_at, updated_at
                    )
                    VALUES (%s, %s, %s, %s, 'uploading', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
                    """,
                    (image_id, household, user_id, image_type, object_key),
                )
                save_request_result(cursor, key_scope, {"image_id": image_id})
                reservation = ImageUploadReservation(image_id, "uploading", object_key)

        connection.commit()
    except Exception:
        connection.rollback()
        raise

    return reservation


def mark_image_stored(
    connection: Connection,
    *,
    household_id: UUID,
    image_id: str,
) -> bool:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            UPDATE household_image
            SET status = 'stored', updated_at = UTC_TIMESTAMP(6)
            WHERE household_id = %s AND id = %s AND status = 'uploading'
            """,
            (str(household_id), image_id),
        )
        return cursor.rowcount == 1


def mark_image_upload_failed(connection: Connection, *, household_id: UUID, image_id: str) -> None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            UPDATE household_image
            SET status = 'upload_failed', updated_at = UTC_TIMESTAMP(6)
            WHERE household_id = %s AND id = %s AND status = 'uploading'
            """,
            (str(household_id), image_id),
        )


class ImageDeletionForbidden(Exception):
    """Only an active parent can delete a household image."""


class ImageDeletionConflict(Exception):
    """An upload or finalization is still in progress."""


def begin_image_deletion(
    connection: Connection, *, household_id: UUID, image_id: UUID, user_id: str
) -> tuple[str, ...]:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT membership.role, image.status, image.original_object_key, "
                "image.finalized_object_key " + _IMAGE_FOR_ACTIVE_MEMBER + " FOR UPDATE",
                (str(household_id), str(image_id), user_id),
            )
            row = cursor.fetchone()
            if row is None:
                raise ImageHouseholdNotFound
            role, status, original_key, finalized_key = row
            if role != "parent":
                raise ImageDeletionForbidden
            if status in ("uploading", "finalizing"):
                raise ImageDeletionConflict
            if status == "deleted":
                keys = ()
            else:
                if status != "deleting":
                    cursor.execute(
                        """
                        UPDATE household_image
                        SET status = 'deleting', updated_at = UTC_TIMESTAMP(6)
                        WHERE household_id = %s AND id = %s
                        """,
                        (str(household_id), str(image_id)),
                    )
                keys = (original_key, finalized_key) if finalized_key else (original_key,)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return keys


def finish_image_deletion(connection: Connection, *, household_id: UUID, image_id: UUID) -> None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            UPDATE household_image
            SET status = 'deleted', updated_at = UTC_TIMESTAMP(6)
            WHERE household_id = %s AND id = %s AND status = 'deleting'
            """,
            (str(household_id), str(image_id)),
        )
        if cursor.rowcount != 1:
            cursor.execute(
                "SELECT status FROM household_image WHERE household_id = %s AND id = %s",
                (str(household_id), str(image_id)),
            )
            if cursor.fetchone() != ("deleted",):
                raise RuntimeError("Image deletion could not be completed")


def begin_schedule_image_deletion(
    connection: Connection, *, household_id: UUID, image_id: UUID
) -> str | None:
    """Claim cleanup for a schedule image belonging to the graph's household."""
    params = (str(household_id), str(image_id))
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT status, original_object_key FROM household_image
                WHERE household_id = %s AND id = %s AND image_type = 'meal_schedule'
                FOR UPDATE
                """,
                params,
            )
            row = cursor.fetchone()
            if row is None:
                raise ImageHouseholdNotFound
            status, key = row
            if status not in ("stored", "upload_failed", "deleting", "deleted"):
                raise ImageDeletionConflict
            if status in ("stored", "upload_failed"):
                cursor.execute(
                    """
                    UPDATE household_image SET status = 'deleting', updated_at = UTC_TIMESTAMP(6)
                    WHERE household_id = %s AND id = %s
                    """,
                    params,
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return None if status == "deleted" else key
