import logging
import os
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from pymysql.err import MySQLError

from .graphs.runner import InMemoryJobLedger
from .job_status import JobSummary, get_household_job_summary
from .mysql_connection import open_local_mysql
from .mysql_job_creation import IdempotencyConflict, create_job_once
from .mysql_job_reader import read_mysql_job_summary

logger = logging.getLogger(__name__)

app = FastAPI(title="Fridge Planner API")
job_ledger = InMemoryJobLedger()

DINNER_PLAN_ROUTE = "/v1/households/{hid}/dinner-plans"


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    household_ids: frozenset[str]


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


def get_authenticated_user() -> AuthenticatedUser | None:
    """Resolve the verified user and memberships after auth integration."""
    return None


def get_authorized_household_ids(
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> frozenset[str] | None:
    return None if user is None else user.household_ids


def job_error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": str(uuid4()),
            }
        },
        headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else None,
    )


@app.get("/v1/households/{hid}/jobs/{job_id}", response_model=None)
def read_job(
    hid: str,
    job_id: str,
    authorized_household_ids: Annotated[
        frozenset[str] | None, Depends(get_authorized_household_ids)
    ],
) -> JobSummary | JSONResponse:
    if authorized_household_ids is None:
        return job_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    if hid not in authorized_household_ids:
        return job_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    if os.environ.get("ONEEAT_JOB_READER") == "mysql":
        try:
            with open_local_mysql() as connection:
                summary = read_mysql_job_summary(connection, job_id, hid)
        except (MySQLError, OSError):
            logger.exception("job store unavailable")
            return job_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")
    else:
        summary = get_household_job_summary(job_ledger, job_id, hid)

    if summary is None:
        return job_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.")

    return summary


@app.post(DINNER_PLAN_ROUTE, status_code=202, response_model=DinnerPlanAccepted)
def start_dinner_plan(
    hid: str,
    request: DinnerPlanRequest,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> DinnerPlanAccepted | JSONResponse:
    if user is None:
        return job_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.")

    if hid not in user.household_ids:
        return job_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.")

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return job_error(422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.")

    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return job_error(503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.")

    try:
        with open_local_mysql() as connection:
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
        return job_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
        )
    except (MySQLError, OSError):
        logger.exception("job store unavailable")
        return job_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.")

    return DinnerPlanAccepted(job_id=job_id)
