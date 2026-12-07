import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.auth.membership_reader import HouseholdRole
from app.db.connection import open_mysql
from app.db.households.invitation_acceptance import (
    InvitationAlreadyMember,
    InvitationMembershipRevoked,
    InvitationUnavailable,
    accept_invitation_once,
)
from app.db.households.invitations import InvitationKeyConflict

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class InvitationAcceptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class InvitationAccepted(BaseModel):
    household_id: str
    role: HouseholdRole


@router.post(
    "/invitations/accept",
    status_code=201,
    response_model=InvitationAccepted,
    responses=documented_errors(401, 404, 409, 503),
)
def accept_invitation(
    request: InvitationAcceptRequest,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> InvitationAccepted | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    phase = "store"
    try:
        with open_mysql() as connection:
            household_id, role = accept_invitation_once(
                connection,
                user_id=user.user_id,
                token=request.token,
                request_key=request_key,
            )
    except InvitationUnavailable:
        return api_error(
            404,
            "INVITATION_NOT_FOUND",
            "사용할 수 있는 초대를 찾을 수 없습니다.",
            no_store=True,
        )
    except InvitationMembershipRevoked:
        return api_error(409, "MEMBERSHIP_REVOKED", "철회된 가구 멤버십입니다.", no_store=True)
    except InvitationAlreadyMember:
        return api_error(409, "ALREADY_MEMBER", "이미 이 가구의 구성원입니다.", no_store=True)
    except InvitationKeyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError) as error:
        logger.error(
            "invitation acceptance unavailable phase=%s exception_type=%s",
            phase,
            type(error).__name__,
        )
        return api_error(
            503,
            "INVITATION_STORE_UNAVAILABLE",
            "잠시 후 다시 시도해 주세요.",
            no_store=True,
        )

    response.headers["Cache-Control"] = "no-store"
    return InvitationAccepted(household_id=household_id, role=role)
