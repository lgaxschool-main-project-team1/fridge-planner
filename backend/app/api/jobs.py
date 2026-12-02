"""Job routes: read a household job and start a dinner plan (graph A)."""

import logging
import os
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import ErrorResponse, api_error
from app.api.job_models import JobSnapshot
from app.db.connection import open_mysql
from app.graphs.runner import InMemoryJobLedger
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job
from app.jobs.reader import read_mysql_job_summary
from app.jobs.status import JobSummary, get_household_job_summary

logger = logging.getLogger(__name__)
router = APIRouter()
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


def get_authorized_household_ids(
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> frozenset[str] | None:
    return None if user is None else user.household_ids


@router.get(
    "/v1/households/{hid}/jobs/{job_id}",
    response_model=None,
    responses={
        200: {"model": JobSnapshot},
        401: {"model": ErrorResponse, "description": "로그인 필요"},
        404: {"model": ErrorResponse, "description": "작업 없음 또는 조회 권한 없음"},
        503: {"model": ErrorResponse, "description": "작업 저장소 오류"},
    },
)
def read_job(
    hid: str,
    job_id: str,
    response: Response,
    authorized_household_ids: Annotated[
        frozenset[str] | None, Depends(get_authorized_household_ids)
    ],
) -> JobSummary | JSONResponse:
    if authorized_household_ids is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    if hid not in authorized_household_ids:
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.", no_store=True)

    if os.environ.get("ONEEAT_JOB_READER") == "mysql":
        try:
            with open_mysql() as connection:
                summary = read_mysql_job_summary(connection, job_id, hid)
        except (MySQLError, OSError):
            logger.exception("job store unavailable")
            return api_error(
                503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
            )
    else:
        summary = get_household_job_summary(job_ledger, job_id, hid)

    if summary is None:
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.", no_store=True)

    response.headers["Cache-Control"] = "no-store"
    return summary


@router.post(
    DINNER_PLAN_ROUTE,
    status_code=202,
    response_model=DinnerPlanAccepted,
    responses={
        401: {"model": ErrorResponse, "description": "로그인 필요"},
        404: {"model": ErrorResponse, "description": "가구 없음 또는 접근 권한 없음"},
        409: {"model": ErrorResponse, "description": "멱등성 키 충돌"},
        503: {"model": ErrorResponse, "description": "작업 저장소 사용 불가"},
    },
)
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
            job_id, created = create_job_once(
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

    if created:
        try:
            publish_job(job_id)
        except Exception as error:
            # The queued job has committed and can be picked up by recovery.
            logger.warning(
                "job start dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )

    return DinnerPlanAccepted(job_id=job_id)
