"""Parent-facing intake and status for custom challenge vegetables."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pymysql.err import MySQLError

from app.api.errors import api_error, documented_errors
from app.api.households.challenge import User, _access_error, _store_error, _tools
from app.db.connection import open_mysql
from app.db.households.challenge import ChallengeForbidden
from app.db.households.challenge_requests import (
    VegetableNotAccepted,
    list_requests,
    request_vegetable_review,
)
from app.db.households.profiles import ProfileNotFound

router = APIRouter(prefix="/v1/households/{hid}/challenge", tags=["households"])


class VegetableIntake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class VegetableReview(BaseModel):
    vegetable: str
    status: Literal["pending_review", "linked", "rejected"]
    ingredient_id: str | None
    rejection_reason: str | None
    submitted_at: datetime


@router.post(
    "/requests",
    status_code=202,
    response_model=VegetableReview,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def submit_vegetable(
    hid: UUID, request: VegetableIntake, user: User, response: Response
) -> VegetableReview | JSONResponse:
    if (error := _access_error(hid, user)) is not None:
        return error
    assert user is not None
    try:
        with open_mysql() as connection:
            review = request_vegetable_review(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                raw_name=request.name,
                tools=_tools(),
            )
    except ChallengeForbidden:
        return api_error(403, "FORBIDDEN", "부모만 도전 채소를 요청할 수 있습니다.", no_store=True)
    except ProfileNotFound:
        return api_error(409, "PROFILE_REQUIRED", "가족 조건을 먼저 등록해 주세요.", no_store=True)
    except VegetableNotAccepted as error:
        return api_error(
            422,
            "CHALLENGE_REQUEST_UNAVAILABLE",
            "이 이름으로 검수를 요청할 수 없습니다.",
            no_store=True,
            fields=[{"loc": ["body", "name"], "type": error.reason}],
        )
    except (MySQLError, OSError, ValueError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return VegetableReview(**review)


@router.get(
    "/requests",
    response_model=list[VegetableReview],
    responses=documented_errors(401, 403, 404, 503),
)
def get_vegetable_requests(
    hid: UUID, user: User, response: Response
) -> list[VegetableReview] | JSONResponse:
    if (error := _access_error(hid, user)) is not None:
        return error
    try:
        with open_mysql() as connection:
            requests = list_requests(connection, str(hid))
    except (MySQLError, OSError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return [VegetableReview(**request) for request in requests]
