"""Read and update a household's school-meal source."""

import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.meal_source import (
    MealSource,
    MealSourceForbidden,
    MealSourceNotFound,
    MealSourceVersionConflict,
    normalize_institution_name,
    photo_source_id,
    read_meal_source,
    update_meal_source,
)
from app.tools.neis_client import SOURCE_PATTERN
from app.tools.neis_schools import SchoolDirectoryUnavailable, get_school_name

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)
MEAL_SOURCE_ROUTE = "/households/{hid}/meal-source"
MealSourceKind = Literal["elementary_school", "kindergarten", "daycare"]


class MealSourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    kind: MealSourceKind
    institution_name: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None
    school_id: Annotated[str, Field(max_length=16)] | None = None

    @model_validator(mode="after")
    def validate_school_id(self):
        if self.kind == "elementary_school":
            if self.school_id is None or SOURCE_PATTERN.fullmatch(self.school_id) is None:
                raise ValueError("Elementary schools require a valid NEIS school ID")
        elif self.school_id is not None:
            raise ValueError("School ID is only used for elementary schools")
        elif self.institution_name is None:
            raise ValueError("Photo sources require an institution name")
        return self


class MealSourceSelection(BaseModel):
    kind: MealSourceKind
    institution_name: str
    source_id: str


class MealSourceResponse(BaseModel):
    household_id: UUID
    version: int
    source: MealSourceSelection | None


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if not user.is_parent_in(household_id):
        return api_error(403, "FORBIDDEN", "급식 출처는 부모만 관리할 수 있습니다.", no_store=True)
    return None


def _response(
    hid: UUID, response: Response, version: int, source: MealSource | None
) -> MealSourceResponse:
    response.headers["Cache-Control"] = "no-store"
    return MealSourceResponse(
        household_id=hid,
        version=version,
        source=MealSourceSelection.model_validate(source, from_attributes=True) if source else None,
    )


def _store_error() -> JSONResponse:
    logger.exception("Household meal source store unavailable")
    return api_error(
        503, "MEAL_SOURCE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _version_conflict() -> JSONResponse:
    return api_error(409, "VERSION_CONFLICT", "급식 출처를 다시 조회해 주세요.", no_store=True)


@router.get(
    MEAL_SOURCE_ROUTE,
    response_model=MealSourceResponse,
    responses=documented_errors(401, 403, 404, 503),
)
def get_meal_source(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> MealSourceResponse | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            state = read_meal_source(connection, household_id=str(hid))
    except (MySQLError, OSError):
        return _store_error()
    return _response(hid, response, *state)


@router.put(
    MEAL_SOURCE_ROUTE,
    response_model=MealSourceResponse,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def put_meal_source(
    hid: UUID,
    request: MealSourceUpdate,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> MealSourceResponse | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    if request.school_id is not None:
        # Reject stale requests before calling NEIS. The write transaction still
        # checks the version again in case it changed during the remote lookup.
        try:
            with open_mysql() as connection:
                version, _ = read_meal_source(connection, household_id=str(hid))
        except (MySQLError, OSError):
            return _store_error()
        if version != request.expected_version:
            return _version_conflict()
        try:
            official_name = get_school_name(request.school_id)
        except SchoolDirectoryUnavailable:
            return api_error(
                503,
                "SCHOOL_DIRECTORY_UNAVAILABLE",
                "학교 정보를 잠시 후 다시 시도해 주세요.",
                no_store=True,
            )
        if official_name is None:
            return api_error(404, "SCHOOL_NOT_FOUND", "초등학교를 찾을 수 없습니다.", no_store=True)
        institution_name = normalize_institution_name(official_name)
        source_id = request.school_id
    else:
        assert request.institution_name is not None
        institution_name = normalize_institution_name(request.institution_name)
        source_id = photo_source_id(institution_name)
    source = MealSource(request.kind, institution_name, source_id)
    try:
        with open_mysql() as connection:
            saved = update_meal_source(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                expected_version=request.expected_version,
                source=source,
            )
    except MealSourceNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except MealSourceForbidden:
        return api_error(403, "FORBIDDEN", "급식 출처는 부모만 관리할 수 있습니다.", no_store=True)
    except MealSourceVersionConflict:
        return _version_conflict()
    except (MySQLError, OSError):
        return _store_error()
    return _response(hid, response, *saved)
