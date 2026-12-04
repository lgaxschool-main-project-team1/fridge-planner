"""Start a photo-based school meal import."""

import logging
import os
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pymysql.connections import Connection
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.images import read_image_status
from app.db.households.meal_source import photo_source_id, read_meal_source
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job

logger = logging.getLogger(__name__)
router = APIRouter()
PHOTO_IMPORT_ROUTE = "/v1/households/{hid}/school-meals/imports"


class SchoolMealPhotoImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["photo"]
    institution_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    image_id: UUID


class SchoolMealImportAccepted(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"


class ScheduleImageNotFound(Exception):
    """The photo is missing, outside the household, or unavailable for import."""


class MealSourceMismatch(Exception):
    """The requested institution is different from the household's current source."""


@router.post(
    PHOTO_IMPORT_ROUTE,
    status_code=202,
    response_model=SchoolMealImportAccepted,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def start_school_meal_import(
    hid: UUID,
    request: SchoolMealPhotoImport,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> SchoolMealImportAccepted | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    household_id = str(hid)
    if household_id not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if not user.is_parent_in(household_id):
        return api_error(403, "FORBIDDEN", "급식은 부모만 등록할 수 있습니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.", no_store=True
        )

    source_id = photo_source_id(request.institution_name)
    payload = {
        "source_type": request.source_type,
        "source_id": source_id,
        "image_id": str(request.image_id),
    }

    # A replay still returns the original job if the photo or selected source has changed.
    def prepare_photo_import(connection: Connection) -> dict[str, Any]:
        if read_image_status(
            connection, household_id=hid, image_id=request.image_id, user_id=user.user_id
        ) != ("meal_schedule", "stored"):
            raise ScheduleImageNotFound
        _, selected = read_meal_source(connection, household_id=household_id, lock=True)
        if selected is None:
            return payload
        if photo_source_id(selected.institution_name) != source_id:
            raise MealSourceMismatch
        return {**payload, "source_id": selected.source_id}

    try:
        with open_mysql() as connection:
            job_id, created = create_job_once(
                connection,
                household_id=household_id,
                created_by=user.user_id,
                request_path=PHOTO_IMPORT_ROUTE,
                idempotency_key=request_key,
                graph="school_meal",
                request_payload=payload,
                prepare_new_job=prepare_photo_import,
            )
    except ScheduleImageNotFound:
        return api_error(404, "IMAGE_NOT_FOUND", "식단표 사진을 찾을 수 없습니다.", no_store=True)
    except MealSourceMismatch:
        return api_error(
            409, "MEAL_SOURCE_MISMATCH", "설정된 급식 출처를 확인해 주세요.", no_store=True
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError):
        logger.exception("School meal job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)

    if created:
        try:
            publish_job(job_id)
        except Exception as error:
            logger.warning(
                "School meal job dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )
    response.headers["Cache-Control"] = "no-store"
    return SchoolMealImportAccepted(job_id=job_id)
