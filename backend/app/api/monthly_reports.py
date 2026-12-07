"""Start and view the parent-only demo monthly report."""

import logging
import os
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.monthly_reports import (
    ReportChildNotFound,
    ReportProfileInvalid,
    read_monthly_reports,
    start_monthly_report,
)
from app.jobs.dispatch import publish_job

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}/monthly-reports")
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
Month = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")]


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    child_id: UUID
    month: Month
    data_source: Literal["demo_30d"]


class ReportAccepted(BaseModel):
    job_id: UUID


class ReportSummary(BaseModel):
    report_id: UUID
    child_id: UUID
    month: Month
    generated_at: datetime
    data_source: Literal["mock"]


class ReportList(BaseModel):
    items: list[ReportSummary]
    next_cursor: str | None


class ReportDetail(ReportSummary):
    report: dict[str, Any]


def _parent_error(user: AuthenticatedUser | None, hid: UUID) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if not user.is_parent_in(str(hid)):
        return api_error(403, "FORBIDDEN", "부모만 월간 리포트를 볼 수 있습니다.", no_store=True)
    return None


def _unavailable() -> JSONResponse:
    return api_error(503, "REPORT_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)


@router.post(
    "",
    status_code=202,
    response_model=ReportAccepted,
    responses=documented_errors(401, 403, 404, 500, 503),
)
def start_report(
    hid: UUID, request: ReportRequest, response: Response, user: User
) -> ReportAccepted | JSONResponse:
    if (error := _parent_error(user, hid)) is not None:
        return error
    assert user is not None
    month = date.fromisoformat(f"{request.month}-01")
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    if month > today:
        return api_error(422, "FUTURE_REPORT_MONTH", "미래 월은 선택할 수 없습니다.", no_store=True)
    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return _unavailable()

    try:
        with open_mysql() as connection:
            job_id, created = start_monthly_report(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                child_id=str(request.child_id),
                month=month,
                as_of=today if month == today.replace(day=1) else None,
            )
    except ReportProfileInvalid:
        logger.error("Stored monthly report profile is invalid")
        return api_error(
            500,
            "REPORT_DATA_INVALID",
            "리포트에 사용할 가족 정보를 읽을 수 없습니다.",
            no_store=True,
        )
    except ReportChildNotFound:
        return api_error(
            404, "REPORT_CHILD_NOT_FOUND", "아이 정보를 찾을 수 없습니다.", no_store=True
        )
    except (MySQLError, OSError):
        logger.exception("Monthly report store unavailable")
        return _unavailable()

    if created:
        try:
            publish_job(job_id)
        except Exception:
            logger.warning("Monthly report job publish failed")
    response.headers["Cache-Control"] = "no-store"
    return ReportAccepted(job_id=UUID(job_id))


@router.get("", response_model=ReportList, responses=documented_errors(401, 403, 404, 503))
def list_reports(
    hid: UUID,
    response: Response,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=47)] = None,
) -> ReportList | JSONResponse:
    if (error := _parent_error(user, hid)) is not None:
        return error
    before = None
    if cursor is not None:
        try:
            month, job_id = cursor.split("|")
            day = date.fromisoformat(f"{month}-01")
            if day.year < 1000 or day.isoformat()[:7] != month or str(UUID(job_id)) != job_id:
                raise ValueError
            before = (day, job_id)
        except ValueError:
            return api_error(422, "INVALID_CURSOR", "조회 위치를 확인해 주세요.", no_store=True)
    try:
        with open_mysql() as connection:
            rows = read_monthly_reports(
                connection, household_id=str(hid), before=before, limit=limit + 1
            )
    except (MySQLError, OSError):
        logger.exception("Monthly report store unavailable")
        return _unavailable()
    next_cursor = (
        f"{rows[limit - 1]['month']}|{rows[limit - 1]['report_id']}" if len(rows) > limit else None
    )
    response.headers["Cache-Control"] = "no-store"
    return ReportList(items=[ReportSummary(**row) for row in rows[:limit]], next_cursor=next_cursor)


@router.get(
    "/{report_id}",
    response_model=ReportDetail,
    responses=documented_errors(401, 403, 404, 500, 503),
)
def get_report(
    hid: UUID, report_id: UUID, response: Response, user: User
) -> ReportDetail | JSONResponse:
    if (error := _parent_error(user, hid)) is not None:
        return error
    try:
        with open_mysql() as connection:
            rows = read_monthly_reports(connection, household_id=str(hid), report_id=str(report_id))
    except (MySQLError, OSError):
        logger.exception("Monthly report store unavailable")
        return _unavailable()
    except (TypeError, ValueError):
        logger.error("Stored monthly report is invalid")
        return api_error(500, "REPORT_DATA_INVALID", "리포트를 표시할 수 없습니다.", no_store=True)
    if not rows:
        return api_error(404, "REPORT_NOT_FOUND", "리포트를 찾을 수 없습니다.", no_store=True)
    response.headers["Cache-Control"] = "no-store"
    return ReportDetail(**rows[0])
