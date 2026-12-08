import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.invitations import (
    InvitationForbidden,
    InvitationHouseholdNotFound,
    InvitationKeyConflict,
    issue_member_invitation_once,
)

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class InvitationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["member"]


class InvitationCreated(BaseModel):
    invitation_id: str
    token: str
    expires_at: datetime
    role: Literal["member"]


@router.post(
    "/households/{hid}/invitations",
    status_code=201,
    response_model=InvitationCreated,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def create_invitation(
    hid: UUID,
    request: InvitationCreateRequest,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> InvitationCreated | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    phase = "signing_key"
    try:
        signing_key = Path(os.environ["ONEEAT_INVITATION_KEY_FILE"]).read_bytes()
        phase = "store"
        with open_mysql() as connection:
            invitation = issue_member_invitation_once(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                request_key=request_key,
                signing_key=signing_key,
            )
    except InvitationHouseholdNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except InvitationForbidden:
        return api_error(403, "FORBIDDEN", "가구 초대를 발급할 권한이 없습니다.", no_store=True)
    except InvitationKeyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError) as error:
        logger.error(
            "invitation store unavailable phase=%s exception_type=%s", phase, type(error).__name__
        )
        return api_error(
            503, "INVITATION_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )

    response.headers["Cache-Control"] = "no-store"
    return InvitationCreated(
        invitation_id=invitation.invitation_id,
        token=invitation.token,
        expires_at=invitation.expires_at,
        role=request.role,
    )
