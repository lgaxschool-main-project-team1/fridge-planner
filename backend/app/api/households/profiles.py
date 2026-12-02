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
from app.db.households.profiles import (
    AllergyConsentRequired,
    ProfileForbidden,
    ProfileMemberMismatch,
    ProfileNotFound,
    ProfileVersionConflict,
    UnknownProfileIngredient,
    read_household_profile,
    update_household_profile,
)

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Affiliation = Literal["elementary_school", "kindergarten", "daycare", "none"]


class ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileMember(ProfileModel):
    member_id: UUID
    kind: Literal["adult", "child"]
    nickname: ShortText
    age: Annotated[int, Field(strict=True, ge=4, le=8)] | None = None
    affiliation: Affiliation | None = None

    @model_validator(mode="after")
    def check_child_fields(self):
        if self.kind == "child" and (self.age is None or self.affiliation is None):
            raise ValueError("Child age and affiliation are required")
        if self.kind == "adult" and (self.age is not None or self.affiliation is not None):
            raise ValueError("Age and affiliation are only collected for children")
        return self


class ProfileAllergy(ProfileModel):
    member_id: UUID
    status: Literal["present", "absent", "unknown"]
    ingredients: list[ShortText] = Field(max_length=30)

    @model_validator(mode="after")
    def check_ingredients(self):
        if (self.status == "present") != bool(self.ingredients):
            raise ValueError("Ingredients are required exactly when an allergy is present")
        return self


class ProfilePatch(ProfileModel):
    expected_version: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    members: list[ProfileMember] | None = Field(default=None, max_length=20)
    adult_goal: ShortText | None = None
    allergies: list[ProfileAllergy] | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def check_changes(self):
        fields = self.model_fields_set - {"expected_version"}
        if not fields:
            raise ValueError("At least one profile field must be supplied")
        for field in fields & {"members", "allergies"}:
            rows = getattr(self, field)
            if rows is None or len({row.member_id for row in rows}) != len(rows):
                raise ValueError("Member lists must contain unique IDs")
        return self


class ProfileResponse(ProfileModel):
    household_id: str
    version: int
    members: list[ProfileMember]
    adult_count: int
    child_count: int
    adult_goal: str | None
    allergies: list[ProfileAllergy]


def _profile_response(household_id: str, state: tuple, response: Response) -> ProfileResponse:
    version, profile, allergies = state
    by_member = {row["member_id"]: row for row in allergies}
    members = profile["members"]
    adults = sum(member["kind"] == "adult" for member in members)
    response.headers["Cache-Control"] = "no-store"
    return ProfileResponse(
        household_id=household_id,
        version=version,
        members=members,
        adult_count=adults,
        child_count=len(members) - adults,
        adult_goal=profile["adult_goal"],
        allergies=[
            by_member.get(
                member["member_id"],
                {"member_id": member["member_id"], "status": "unknown", "ingredients": []},
            )
            for member in members
        ],
    )


def _profile_error(error: Exception) -> JSONResponse:
    if isinstance(error, ProfileNotFound):
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if isinstance(error, ProfileForbidden):
        return api_error(403, "FORBIDDEN", "가족 조건을 관리할 권한이 없습니다.", no_store=True)
    if isinstance(error, AllergyConsentRequired):
        return api_error(
            403,
            "ALLERGY_CONSENT_REQUIRED",
            "알레르기 정보에 대한 별도 동의가 필요합니다.",
            no_store=True,
        )
    if isinstance(error, ProfileVersionConflict):
        return api_error(
            409, "VERSION_CONFLICT", "최신 가족 조건을 다시 조회해 주세요.", no_store=True
        )
    if isinstance(error, ProfileMemberMismatch):
        return api_error(
            422,
            "PROFILE_MEMBER_NOT_FOUND",
            "알레르기 정보의 구성원을 확인해 주세요.",
            no_store=True,
        )
    if isinstance(error, UnknownProfileIngredient):
        return api_error(
            422,
            "UNKNOWN_ALLERGY_INGREDIENT",
            "알레르기 재료 이름을 확인해 주세요.",
            no_store=True,
            fields=[
                {
                    "loc": ["body", "allergies", member, "ingredients", ingredient],
                    "type": "unknown_allergy_ingredient",
                }
                for member, ingredient in error.positions
            ],
        )
    mysql_code = error.args[0] if isinstance(error, MySQLError) and error.args else None
    logger.error(
        "household profile store unavailable exception_type=%s mysql_code=%s",
        type(error).__name__,
        mysql_code if type(mysql_code) is int else None,
    )
    return api_error(503, "PROFILE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)


@router.get(
    "/households/{hid}/profile",
    response_model=ProfileResponse,
    responses=documented_errors(401, 403, 404, 503),
)
def get_profile(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ProfileResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    try:
        with open_mysql() as connection:
            profile = read_household_profile(
                connection, household_id=str(hid), user_id=user.user_id
            )
    except (ProfileNotFound, ProfileForbidden, MySQLError, OSError, KeyError, ValueError) as error:
        return _profile_error(error)
    return _profile_response(str(hid), profile, response)


@router.patch(
    "/households/{hid}/profile",
    response_model=ProfileResponse,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def patch_profile(
    hid: UUID,
    request: ProfilePatch,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ProfileResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    try:
        with open_mysql() as connection:
            profile = update_household_profile(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                expected_version=request.expected_version,
                changes=request.model_dump(
                    mode="json", exclude_unset=True, exclude={"expected_version"}
                ),
            )
    except (
        ProfileNotFound,
        ProfileForbidden,
        AllergyConsentRequired,
        ProfileVersionConflict,
        ProfileMemberMismatch,
        UnknownProfileIngredient,
        MySQLError,
        OSError,
        KeyError,
        ValueError,
    ) as error:
        return _profile_error(error)
    return _profile_response(str(hid), profile, response)
