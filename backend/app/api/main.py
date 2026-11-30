import logging
import os
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from pymysql.err import MySQLError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import auth as auth_api
from app.api import household_consents as household_consents_api
from app.api import household_images as household_images_api
from app.api import household_invitations as household_invitations_api
from app.api import household_profiles as household_profiles_api
from app.api import households as households_api
from app.api import invitation_acceptance as invitation_acceptance_api
from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import (
    api_error,
    request_validation_error_handler,
    routing_error_handler,
    unexpected_error_handler,
)
from app.api.request_id import RequestIDMiddleware
from app.db.connection import open_mysql
from app.graphs.runner import InMemoryJobLedger
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.reader import read_mysql_job_summary
from app.jobs.status import JobSummary, get_household_job_summary

logger = logging.getLogger(__name__)

app = FastAPI(title="Fridge Planner API")
app.add_middleware(RequestIDMiddleware)
app.include_router(auth_api.router)
app.include_router(households_api.router)
app.include_router(household_consents_api.router)
app.include_router(household_profiles_api.router)
app.include_router(household_invitations_api.router)
app.include_router(invitation_acceptance_api.router)
app.include_router(household_images_api.router)
app.add_exception_handler(auth_api.AuthUnavailable, auth_api.auth_unavailable_handler)
app.add_exception_handler(RequestValidationError, request_validation_error_handler)
app.add_exception_handler(StarletteHTTPException, routing_error_handler)
app.add_exception_handler(Exception, unexpected_error_handler)
job_ledger = InMemoryJobLedger()

DINNER_PLAN_ROUTE = "/v1/households/{hid}/dinner-plans"


class DinnerPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meal_date: date
    adult_lunch: str | None = None
    adult_goal: str | None = None


class DinnerPlanAccepted(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"


@app.get("/health")
def health() -> dict[str, str]:
    """Report API process liveness."""
    return {"status": "ok"}


def get_authorized_household_ids(
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> frozenset[str] | None:
    return None if user is None else user.household_ids


@app.get("/v1/households/{hid}/jobs/{job_id}", response_model=None)
def read_job(
    hid: str,
    job_id: str,
    authorized_household_ids: Annotated[
        frozenset[str] | None, Depends(get_authorized_household_ids)
    ],
) -> JobSummary | JSONResponse:
    if authorized_household_ids is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    if hid not in authorized_household_ids:
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    if os.environ.get("ONEEAT_JOB_READER") == "mysql":
        try:
            with open_mysql() as connection:
                summary = read_mysql_job_summary(connection, job_id, hid)
        except (MySQLError, OSError):
            logger.exception("job store unavailable")
            return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")
    else:
        summary = get_household_job_summary(job_ledger, job_id, hid)

    if summary is None:
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    return summary


@app.post(DINNER_PLAN_ROUTE, status_code=202, response_model=DinnerPlanAccepted)
def start_dinner_plan(
    hid: str,
    request: DinnerPlanRequest,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DinnerPlanAccepted | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    if hid not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.")

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.")

    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.")

    try:
        with open_mysql() as connection:
            job_id = create_job_once(
                connection,
                household_id=hid,
                created_by=user.user_id,
                request_path=DINNER_PLAN_ROUTE,
                idempotency_key=request_key,
                graph="dinner_plan",
                request_payload=request.model_dump(mode="json", exclude_none=True),
            )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
        )
    except (MySQLError, OSError):
        logger.exception("job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")

    return DinnerPlanAccepted(job_id=job_id)
