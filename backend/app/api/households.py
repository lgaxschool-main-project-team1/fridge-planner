import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error
from app.db.connection import open_mysql
from app.db.households import HouseholdCreationConflict, create_household_once

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class HouseholdCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]


class HouseholdCreated(BaseModel):
    household_id: str
    display_name: str
    role: Literal["parent"] = "parent"


@router.post("/households", status_code=201, response_model=HouseholdCreated)
def create_household(
    request: HouseholdCreateRequest,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> HouseholdCreated | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.")

    try:
        with open_mysql() as connection:
            household_id = create_household_once(
                connection,
                user_id=user.user_id,
                display_name=request.display_name,
                request_key=request_key,
            )
    except HouseholdCreationConflict:
        return api_error(
            409, "IDEMPOTENCY_CONFLICT", "같은 요청 키에 다른 입력을 사용할 수 없습니다."
        )
    except (MySQLError, OSError, KeyError, ValueError):
        logger.exception("household store unavailable")
        return api_error(503, "HOUSEHOLD_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")

    return HouseholdCreated(household_id=household_id, display_name=request.display_name)
