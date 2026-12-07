import logging
from contextlib import ExitStack, contextmanager
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.auth.membership_reader import HouseholdRole
from app.db.connection import open_mysql
from app.db.households.household import (
    HouseholdCreationConflict,
    HouseholdDetailForbidden,
    HouseholdMembershipNotFound,
    HouseholdRevocationForbidden,
    create_household_once,
    read_household_detail,
    revoke_household_member,
)

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class HouseholdStoreMisconfigured(RuntimeError):
    """The database connection could not be configured."""


@contextmanager
def _open_household_store():
    with ExitStack() as stack:
        try:
            connection = stack.enter_context(open_mysql())
        except (KeyError, ValueError):
            raise HouseholdStoreMisconfigured("MySQL connection settings are invalid") from None
        yield connection


class HouseholdCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]


class HouseholdCreated(BaseModel):
    household_id: str
    display_name: str
    role: Literal["parent"] = "parent"


class HouseholdMemberResponse(BaseModel):
    member_id: str
    nickname: str | None
    role: HouseholdRole


class HouseholdDetailResponse(BaseModel):
    household_id: str
    display_name: str
    members: list[HouseholdMemberResponse]


@router.delete(
    "/households/{hid}/members/{member_id}",
    status_code=204,
    response_class=Response,
    responses=documented_errors(401, 403, 404, 503),
)
def revoke_member(
    hid: UUID,
    member_id: UUID,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> Response:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        with _open_household_store() as connection:
            revoke_household_member(
                connection,
                household_id=str(hid),
                parent_id=user.user_id,
                member_id=str(member_id),
            )
    except HouseholdMembershipNotFound:
        return api_error(404, "MEMBER_NOT_FOUND", "가구 구성원을 찾을 수 없습니다.", no_store=True)
    except HouseholdRevocationForbidden:
        return api_error(
            403, "FORBIDDEN", "이 구성원의 접근을 철회할 권한이 없습니다.", no_store=True
        )
    except (MySQLError, OSError, HouseholdStoreMisconfigured) as error:
        logger.error("household revocation unavailable exception_type=%s", type(error).__name__)
        return api_error(
            503, "HOUSEHOLD_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get(
    "/households/{hid}",
    response_model=HouseholdDetailResponse,
    responses=documented_errors(401, 403, 404, 503),
)
def get_household(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> HouseholdDetailResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    household_id = str(hid)
    try:
        with _open_household_store() as connection:
            detail = read_household_detail(
                connection, household_id=household_id, user_id=user.user_id
            )
    except HouseholdDetailForbidden:
        return api_error(403, "FORBIDDEN", "가구 구성원을 조회할 권한이 없습니다.", no_store=True)
    except (MySQLError, OSError, HouseholdStoreMisconfigured):
        logger.exception("household store unavailable")
        return api_error(
            503, "HOUSEHOLD_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    if detail is None:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)

    display_name, members = detail
    response.headers["Cache-Control"] = "no-store"
    return HouseholdDetailResponse(
        household_id=household_id,
        display_name=display_name,
        members=[
            HouseholdMemberResponse(member_id=member_id, nickname=nickname, role=role)
            for member_id, nickname, role in members
        ],
    )


@router.post(
    "/households",
    status_code=201,
    response_model=HouseholdCreated,
    responses=documented_errors(401, 409, 503),
)
def create_household(
    request: HouseholdCreateRequest,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HouseholdCreated | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    try:
        with _open_household_store() as connection:
            household_id = create_household_once(
                connection,
                user_id=user.user_id,
                display_name=request.display_name,
                request_key=request_key,
            )
    except HouseholdCreationConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError, HouseholdStoreMisconfigured):
        logger.exception("household store unavailable")
        return api_error(
            503, "HOUSEHOLD_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    response.headers["Cache-Control"] = "no-store"
    return HouseholdCreated(household_id=household_id, display_name=request.display_name)
