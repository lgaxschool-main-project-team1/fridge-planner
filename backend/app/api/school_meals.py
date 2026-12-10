"""Start school meal imports and read parent-confirmed meals, per child source."""

import logging
import os
from contextlib import closing
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pymysql.connections import Connection
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.images import read_image_status
from app.db.households.meal_source import (
    MealSourceChildNotFound,
    MealSourceProfileInvalid,
    photo_source_id,
    read_child_meal_source,
    require_meal_source_child,
)
from app.db.school_meal_reader import read_confirmed_school_meals
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job
from app.tools.neis_client import SOURCE_PATTERN
from app.tools.neis_meals import MAX_RANGE_DAYS

logger = logging.getLogger(__name__)
router = APIRouter()
SCHOOL_MEALS_ROUTE = "/v1/households/{hid}/school-meals"
SCHOOL_MEAL_IMPORT_ROUTE = f"{SCHOOL_MEALS_ROUTE}/imports"
Meal = Literal["lunch", "dinner", "snack", "am_snack", "pm_snack"]


class SchoolMealPhotoImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["photo"]
    child_id: UUID
    institution_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    image_id: UUID


class SchoolMealDateRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
    end: Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]

    @model_validator(mode="after")
    def validate_range(self):
        first, last = date.fromisoformat(self.start), date.fromisoformat(self.end)
        if not 0 <= (last - first).days < MAX_RANGE_DAYS:
            raise ValueError(f"The date range must contain 1 to {MAX_RANGE_DAYS} days")
        return self


class SchoolMealNeisImport(SchoolMealDateRange):
    source_type: Literal["neis"]
    child_id: UUID


SchoolMealImport = Annotated[
    SchoolMealPhotoImport | SchoolMealNeisImport, Field(discriminator="source_type")
]


class SchoolMealImportAccepted(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"


class SchoolMealQuery(SchoolMealDateRange):
    child_id: UUID
    meal: Meal | None = None


class SchoolMealMenu(BaseModel):
    menu: str
    allergy_numbers: list[Annotated[int, Field(strict=True, ge=1, le=19)]] | None


class ConfirmedSchoolMeal(BaseModel):
    source_id: str
    date: date
    meal: Meal
    confirmed: Literal[True]
    confirmed_empty: bool
    items: list[SchoolMealMenu]


class SchoolMealList(BaseModel):
    child_id: UUID
    source_id: str | None
    items: list[ConfirmedSchoolMeal]


class ScheduleImageNotFound(Exception):
    """The photo is missing, outside the household, or unavailable for import."""


class MealSourceMismatch(Exception):
    """The requested institution is different from the child's current source."""


class NeisSourceRequired(Exception):
    """The child has no selected NEIS elementary-school source."""


def _profile_error() -> JSONResponse:
    logger.error("Invalid stored household profile for school meals")
    return api_error(
        500, "MEAL_SOURCE_PROFILE_INVALID", "급식 출처를 확인할 수 없습니다.", no_store=True
    )


def _child_not_found() -> JSONResponse:
    return api_error(404, "CHILD_NOT_FOUND", "아이를 찾을 수 없습니다.", no_store=True)


@router.get(
    SCHOOL_MEALS_ROUTE,
    response_model=SchoolMealList,
    responses=documented_errors(401, 404, 500, 503),
)
def list_school_meals(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    query: Annotated[SchoolMealQuery, Query()],
) -> SchoolMealList | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    household_id = str(hid)
    if household_id not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)

    child_id = str(query.child_id)
    try:
        with open_mysql() as connection:
            require_meal_source_child(connection, household_id, child_id)
            _, source = read_child_meal_source(
                connection, household_id=household_id, child_id=child_id
            )
            source_id = source.source_id if source else None
            rows = (
                read_confirmed_school_meals(
                    connection,
                    household_id=household_id,
                    source_id=source_id,
                    start=date.fromisoformat(query.start),
                    end=date.fromisoformat(query.end),
                    meal=query.meal,
                )
                if source_id is not None
                else []
            )
        result = SchoolMealList.model_validate(
            {"child_id": query.child_id, "source_id": source_id, "items": rows}
        )
    except MealSourceChildNotFound:
        return _child_not_found()
    except MealSourceProfileInvalid:
        return _profile_error()
    except (MySQLError, OSError):
        logger.exception("School meal store unavailable")
        return api_error(
            503, "SCHOOL_MEAL_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    except ValueError:
        logger.error("Invalid stored school meals")
        return api_error(
            500, "SCHOOL_MEAL_DATA_INVALID", "급식을 표시할 수 없습니다.", no_store=True
        )

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    SCHOOL_MEAL_IMPORT_ROUTE,
    status_code=202,
    response_model=SchoolMealImportAccepted,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def start_school_meal_import(
    hid: UUID,
    request: SchoolMealImport,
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

    child_id = str(request.child_id)
    if isinstance(request, SchoolMealPhotoImport):
        payload = {
            "source_type": request.source_type,
            "source_id": photo_source_id(request.institution_name),
            "image_id": str(request.image_id),
        }
    else:
        payload = request.model_dump(exclude={"child_id"})
    # The request key covers the child too. The job itself only needs the source, so
    # siblings at the same institution share one active import of the same range.
    request_payload = {**payload, "child_id": child_id}

    # Resolve the source only for a new job. Replays retain the originally selected school.
    def prepare_import(connection: Connection) -> dict[str, Any]:
        # Serialize same-household imports as well as updates to the selected source.
        with closing(connection.cursor()) as cursor:
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
        require_meal_source_child(connection, household_id, child_id)
        _, selected = read_child_meal_source(
            connection, household_id=household_id, child_id=child_id
        )
        if isinstance(request, SchoolMealNeisImport):
            if (
                selected is None
                or selected.kind != "elementary_school"
                or SOURCE_PATTERN.fullmatch(selected.source_id) is None
            ):
                raise NeisSourceRequired
            return {**payload, "source_id": selected.source_id}
        if selected is None:
            return payload
        if photo_source_id(selected.institution_name) != payload["source_id"]:
            raise MealSourceMismatch
        return {**payload, "source_id": selected.source_id}

    def reuse_active_import(connection: Connection, prepared_json: str) -> str | None:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT id FROM agent_job
                WHERE household_id = %s AND graph = 'school_meal'
                  AND status IN ('queued', 'running', 'waiting', 'resuming')
                  AND request_payload = CAST(%s AS JSON)
                ORDER BY created_at, id LIMIT 1
                """,
                (household_id, prepared_json),
            )
            existing = cursor.fetchone()
        if existing is not None:
            return existing[0]
        if isinstance(request, SchoolMealPhotoImport) and read_image_status(
            connection, household_id=hid, image_id=request.image_id, user_id=user.user_id
        ) != ("meal_schedule", "stored"):
            raise ScheduleImageNotFound
        return None

    try:
        with open_mysql() as connection:
            job_id, created = create_job_once(
                connection,
                household_id=household_id,
                created_by=user.user_id,
                request_path=SCHOOL_MEAL_IMPORT_ROUTE,
                idempotency_key=request_key,
                graph="school_meal",
                request_payload=request_payload,
                prepare_new_job=prepare_import,
                reuse_active_job=reuse_active_import,
            )
    except ScheduleImageNotFound:
        return api_error(404, "IMAGE_NOT_FOUND", "식단표 사진을 찾을 수 없습니다.", no_store=True)
    except MealSourceChildNotFound:
        return _child_not_found()
    except MealSourceProfileInvalid:
        return _profile_error()
    except MealSourceMismatch:
        return api_error(
            409, "MEAL_SOURCE_MISMATCH", "설정된 급식 출처를 확인해 주세요.", no_store=True
        )
    except NeisSourceRequired:
        return api_error(
            409,
            "NEIS_MEAL_SOURCE_REQUIRED",
            "급식 조회에 사용할 초등학교를 먼저 설정해 주세요.",
            no_store=True,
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
