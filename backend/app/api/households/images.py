import logging
import os
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, File, Form, Header, Response, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.images import (
    ImageDeletionConflict,
    ImageDeletionForbidden,
    ImageHouseholdNotFound,
    ImageStatus,
    ImageType,
    ImageUploadForbidden,
    ImageUploadKeyConflict,
    begin_image_deletion,
    check_image_upload_permission,
    finish_image_deletion,
    mark_image_stored,
    mark_image_upload_failed,
    read_image_content_key,
    read_image_status,
    reserve_image_upload,
)
from app.tools.images.storage import photo_s3_client as _s3_client
from app.tools.images.validation import (
    FACE_SCORE_THRESHOLD,
    FRIDGE_FACE_SCORE_THRESHOLD,
    MAX_IMAGE_BYTES,
    ImageInspectionUnavailable,
    ImageRejected,
    inspect_image,
)

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class ImageUploaded(BaseModel):
    image_id: str
    status: Literal["stored", "finalized"]


class ImageStatusResponse(BaseModel):
    image_id: UUID
    image_type: ImageType
    status: ImageStatus


@router.get(
    "/households/{hid}/images/{image_id}",
    response_model=ImageStatusResponse,
    responses=documented_errors(401, 404, 503),
)
def get_image_status(
    hid: UUID,
    image_id: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ImageStatusResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        with open_mysql() as connection:
            image = read_image_status(
                connection, household_id=hid, image_id=image_id, user_id=user.user_id
            )
    except (MySQLError, OSError, KeyError, ValueError) as error:
        logger.error("image status unavailable exception_type=%s", type(error).__name__)
        return api_error(
            503, "IMAGE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    if image is None:
        return api_error(404, "IMAGE_NOT_FOUND", "사진을 찾을 수 없습니다.", no_store=True)

    image_type, status = image
    response.headers["Cache-Control"] = "no-store"
    return ImageStatusResponse(image_id=image_id, image_type=image_type, status=status)


@router.get(
    "/households/{hid}/images/{image_id}/content",
    status_code=307,
    response_class=RedirectResponse,
    response_model=None,
    responses={
        **documented_errors(401, 404, 503),
        307: {
            "description": "만료되는 사진 URL로 이동",
            "headers": {
                "Location": {"schema": {"type": "string", "format": "uri"}},
                "Cache-Control": {"schema": {"type": "string", "enum": ["no-store"]}},
                "Referrer-Policy": {"schema": {"type": "string", "enum": ["no-referrer"]}},
            },
        },
    },
)
def get_image_content(
    hid: UUID,
    image_id: UUID,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> RedirectResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        with open_mysql() as connection:
            object_key = read_image_content_key(
                connection, household_id=hid, image_id=image_id, user_id=user.user_id
            )
        if object_key is None:
            return api_error(404, "IMAGE_NOT_FOUND", "사진을 찾을 수 없습니다.", no_store=True)

        bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        if not bucket:
            raise ValueError("ONEEAT_PHOTO_BUCKET is required for image downloads")
        url = _s3_client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": object_key,
                "ResponseCacheControl": "private, no-store",
                "ResponseContentType": "image/jpeg",
            },
            ExpiresIn=60,
        )
    except (BotoCoreError, ClientError, MySQLError, OSError, KeyError, ValueError) as error:
        logger.error("image content unavailable exception_type=%s", type(error).__name__)
        return api_error(
            503, "IMAGE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    return RedirectResponse(
        url,
        status_code=307,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.post(
    "/households/{hid}/images",
    status_code=201,
    response_model=ImageUploaded,
    responses=documented_errors(401, 403, 404, 409, 413, 415, 503),
)
def upload_image(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    image_type: Annotated[ImageType, Form()],
    file: Annotated[UploadFile, File()],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ImageUploaded | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    stage = "membership"
    try:
        with open_mysql() as connection:
            check_image_upload_permission(
                connection,
                household_id=hid,
                user_id=user.user_id,
                image_type=image_type,
            )

        stage = "image_validation"
        original = file.file.read(MAX_IMAGE_BYTES + 1)
        jpeg = inspect_image(
            original,
            document=image_type == "meal_schedule",
            face_score_threshold=(
                FRIDGE_FACE_SCORE_THRESHOLD if image_type == "fridge" else FACE_SCORE_THRESHOLD
            ),
        )
        digest = sha256(image_type.encode("ascii") + b"\0")
        digest.update(original)
        stage = "bucket_config"
        bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
        if not bucket:
            raise ValueError("ONEEAT_PHOTO_BUCKET is required for image uploads")

        stage = "db_reservation"
        with open_mysql() as connection:
            reservation = reserve_image_upload(
                connection,
                household_id=hid,
                user_id=user.user_id,
                image_type=image_type,
                request_key=request_key,
                request_hash=digest.digest(),
            )

        if reservation.object_key is None:
            if reservation.status in ("stored", "finalized"):
                response.headers["Cache-Control"] = "no-store"
                return ImageUploaded(image_id=reservation.image_id, status=reservation.status)
            if reservation.status == "uploading":
                return api_error(
                    409,
                    "IMAGE_UPLOAD_PENDING",
                    "사진 업로드 상태를 다시 확인해 주세요.",
                    no_store=True,
                )
            return api_error(
                409, "IMAGE_UNAVAILABLE", "이 사진을 사용할 수 없습니다.", no_store=True
            )

        try:
            stage = "s3_put"
            try:
                _s3_client().put_object(
                    Bucket=bucket,
                    Key=reservation.object_key,
                    Body=jpeg,
                    ContentType="image/jpeg",
                    CacheControl="private, no-store",
                    IfNoneMatch="*",
                )
            except ClientError as error:
                # A prior attempt can have written this reserved key before losing its response.
                if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 412:
                    raise

            stage = "db_publish"
            with open_mysql() as connection:
                if not mark_image_stored(
                    connection, household_id=hid, image_id=reservation.image_id
                ):
                    raise RuntimeError("Image reservation could not be published")
        except (
            BotoCoreError,
            ClientError,
            MySQLError,
            OSError,
            KeyError,
            ValueError,
            RuntimeError,
        ):
            try:
                with open_mysql() as connection:
                    mark_image_upload_failed(
                        connection, household_id=hid, image_id=reservation.image_id
                    )
            except (MySQLError, OSError, KeyError, ValueError) as error:
                logger.error(
                    "image upload failure could not be recorded exception_type=%s",
                    type(error).__name__,
                )
            raise

    except ImageHouseholdNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except ImageUploadForbidden:
        return api_error(403, "FORBIDDEN", "사진을 올릴 권한이 없습니다.", no_store=True)
    except ImageUploadKeyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except ImageRejected as error:
        return api_error(error.status_code, error.code, str(error), no_store=True)
    except ImageInspectionUnavailable:
        return api_error(
            503,
            "IMAGE_INSPECTION_UNAVAILABLE",
            "잠시 후 다시 시도해 주세요.",
            no_store=True,
        )
    except (
        BotoCoreError,
        ClientError,
        MySQLError,
        OSError,
        KeyError,
        ValueError,
        RuntimeError,
    ) as error:
        logger.error(
            "image upload unavailable stage=%s exception_type=%s", stage, type(error).__name__
        )
        return api_error(
            503, "IMAGE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    response.headers["Cache-Control"] = "no-store"
    return ImageUploaded(image_id=reservation.image_id, status="stored")


class ImageDeleted(BaseModel):
    image_id: UUID
    status: Literal["deleted"]


@router.delete(
    "/households/{hid}/images/{image_id}",
    response_model=ImageDeleted,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def delete_image(
    hid: UUID,
    image_id: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ImageDeleted | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        with open_mysql() as connection:
            keys = begin_image_deletion(
                connection, household_id=hid, image_id=image_id, user_id=user.user_id
            )
        if keys:
            bucket = os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip()
            if not bucket:
                raise ValueError("ONEEAT_PHOTO_BUCKET is required for image deletion")
            s3 = _s3_client()
            for key in keys:
                s3.delete_object(Bucket=bucket, Key=key)
            with open_mysql() as connection:
                finish_image_deletion(connection, household_id=hid, image_id=image_id)
    except ImageHouseholdNotFound:
        return api_error(404, "IMAGE_NOT_FOUND", "사진을 찾을 수 없습니다.", no_store=True)
    except ImageDeletionForbidden:
        return api_error(403, "FORBIDDEN", "사진을 삭제할 권한이 없습니다.", no_store=True)
    except ImageDeletionConflict:
        return api_error(409, "IMAGE_PROCESSING", "사진 처리 후 다시 시도해 주세요.", no_store=True)
    except (
        BotoCoreError,
        ClientError,
        MySQLError,
        OSError,
        KeyError,
        ValueError,
        RuntimeError,
    ) as error:
        logger.error("image deletion unavailable exception_type=%s", type(error).__name__)
        return api_error(
            503, "IMAGE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    response.headers["Cache-Control"] = "no-store"
    return ImageDeleted(image_id=image_id, status="deleted")
