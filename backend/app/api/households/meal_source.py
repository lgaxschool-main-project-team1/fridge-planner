"""Read and update each child's school-meal source."""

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
    MealSourceChildNotFound,
    MealSourceForbidden,
    MealSourceNotFound,
    MealSourceProfileInvalid,
    MealSourceVersionConflict,
    normalize_institution_name,
    photo_source_id,
    read_child_meal_source,
    read_child_meal_sources,
    require_meal_source_child,
    update_child_meal_source,
)
from app.tools.neis_client import SOURCE_PATTERN
from app.tools.neis_schools import SchoolDirectoryUnavailable, get_school_name

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)
MEAL_SOURCES_ROUTE = "/households/{hid}/meal-sources"
CHILD_MEAL_SOURCE_ROUTE = f"{MEAL_SOURCES_ROUTE}/{{child_id}}"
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


class ChildMealSource(BaseModel):
    child_id: UUID
    version: int
    source: MealSourceSelection | None


class MealSourceListResponse(BaseModel):
    household_id: UUID
    items: list[ChildMealSource]


class ChildMealSourceResponse(ChildMealSource):
    household_id: UUID


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if not user.is_parent_in(household_id):
        return api_error(403, "FORBIDDEN", "급식 출처는 부모만 관리할 수 있습니다.", no_store=True)
    return None


def _selection(source: MealSource | None) -> MealSourceSelection | None:
    return MealSourceSelection.model_validate(source, from_attributes=True) if source else None


def _store_error() -> JSONResponse:
    logger.exception("Child meal source store unavailable")
    return api_error(
        503, "MEAL_SOURCE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _profile_error() -> JSONResponse:
    logger.error("Invalid stored household profile for meal sources")
    return api_error(
        500, "MEAL_SOURCE_PROFILE_INVALID", "급식 출처를 확인할 수 없습니다.", no_store=True
    )


def _version_conflict() -> JSONResponse:
    return api_error(409, "VERSION_CONFLICT", "급식 출처를 다시 조회해 주세요.", no_store=True)


def _child_not_found() -> JSONResponse:
    return api_error(404, "CHILD_NOT_FOUND", "아이를 찾을 수 없습니다.", no_store=True)


@router.get(
    MEAL_SOURCES_ROUTE,
    response_model=MealSourceListResponse,
    responses=documented_errors(401, 403, 404, 500, 503),
)
def list_meal_sources(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> MealSourceListResponse | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            rows = read_child_meal_sources(connection, household_id=str(hid))
    except MealSourceProfileInvalid:
        return _profile_error()
    except (MySQLError, OSError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return MealSourceListResponse(
        household_id=hid,
        items=[
            ChildMealSource(child_id=child_id, version=version, source=_selection(source))
            for child_id, version, source in rows
        ],
    )


@router.put(
    CHILD_MEAL_SOURCE_ROUTE,
    response_model=ChildMealSourceResponse,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def put_meal_source(
    hid: UUID,
    child_id: UUID,
    request: MealSourceUpdate,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ChildMealSourceResponse | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    if request.school_id is not None:
        # Reject stale requests before calling NEIS. The write transaction still
        # checks the version again in case it changed during the remote lookup.
        try:
            with open_mysql() as connection:
                require_meal_source_child(connection, str(hid), str(child_id))
                version, _ = read_child_meal_source(
                    connection, household_id=str(hid), child_id=str(child_id)
                )
        except MealSourceChildNotFound:
            return _child_not_found()
        except MealSourceProfileInvalid:
            return _profile_error()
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
            version, saved = update_child_meal_source(
                connection,
                household_id=str(hid),
                child_id=str(child_id),
                user_id=user.user_id,
                expected_version=request.expected_version,
                source=source,
            )
    except MealSourceNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except MealSourceForbidden:
        return api_error(403, "FORBIDDEN", "급식 출처는 부모만 관리할 수 있습니다.", no_store=True)
    except MealSourceChildNotFound:
        return _child_not_found()
    except MealSourceVersionConflict:
        return _version_conflict()
    except MealSourceProfileInvalid:
        return _profile_error()
    except (MySQLError, OSError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return ChildMealSourceResponse(
        household_id=hid, child_id=child_id, version=version, source=_selection(saved)
    )
