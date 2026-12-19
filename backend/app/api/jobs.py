"""Job routes: read a household job and start a dinner plan (graph A)."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import closing
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import ErrorResponse, api_error, documented_errors
from app.api.job_models import JobGraph, JobHistoryPage, JobSnapshot, JobStatus
from app.db.connection import open_mysql
from app.db.households.consents import ServiceConsentRequired, require_service_consent
from app.graphs.runner import InMemoryJobLedger
from app.jobs.cleanup_meal_photos import cleanup_meal_photos
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job
from app.jobs.reader import is_job_id, list_mysql_jobs, read_mysql_job_summary
from app.jobs.status import JobSummary, get_household_job_summary, public_job_snapshot

logger = logging.getLogger(__name__)
router = APIRouter()
job_ledger = InMemoryJobLedger()

DINNER_PLAN_ROUTE = "/v1/households/{hid}/dinner-plans"

# Immediate calendar photo cleanup runs beside the poll that sees a completed meal record.
# The poll waits at most this long (the app gives up after 15 s); a slower cleanup keeps
# running on its own connection, and the 5-minute timer finishes anything it leaves.
IMMEDIATE_PLATE_CLEANUP_WAIT_SECONDS = 8.0
_plate_cleanup_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="plate-cleanup")


def _cleanup_completed_plate(job_id: str, hid: str, bucket: str) -> None:
    with open_mysql() as connection:
        cleanup_meal_photos(connection, bucket=bucket, limit=1, completed_plate_job=(job_id, hid))


def _try_immediate_plate_cleanup(job_id: str, hid: str, bucket: str) -> None:
    """Never let photo cleanup delay or break the completed meal record response."""
    try:
        _plate_cleanup_pool.submit(_cleanup_completed_plate, job_id, hid, bucket).result(
            timeout=IMMEDIATE_PLATE_CLEANUP_WAIT_SECONDS
        )
    except FutureTimeout:
        logger.warning("Immediate plate cleanup still running; responding without waiting")
    except Exception as error:
        logger.warning("Immediate plate cleanup deferred (%s)", type(error).__name__)


class DinnerPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meal_date: date
    adult_lunch: str | None = None
    adult_goal: str | None = None
    skip_challenge_today: StrictBool = False


class DinnerPlanAccepted(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"


def get_authorized_household_ids(
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> frozenset[str] | None:
    return None if user is None else user.household_ids


@router.get(
    "/v1/households/{hid}/jobs",
    response_model=JobHistoryPage,
    responses=documented_errors(401, 404, 503),
)
def get_jobs(
    hid: UUID,
    response: Response,
    authorized_household_ids: Annotated[
        frozenset[str] | None, Depends(get_authorized_household_ids)
    ],
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    graph: JobGraph | None = None,
    status: JobStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=63)] = None,
) -> JobHistoryPage | JSONResponse:
    if authorized_household_ids is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in authorized_household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)

    before = None
    if cursor is not None:
        try:
            timestamp, job_id = cursor.split("|", 1)
            created_at = datetime.fromisoformat(timestamp)
            if (
                created_at.tzinfo is not None
                or created_at.isoformat(timespec="microseconds") != timestamp
                or not is_job_id(job_id)
            ):
                raise ValueError("Invalid job history cursor")
            before = (created_at, job_id)
        except ValueError:
            return api_error(422, "INVALID_CURSOR", "조회 위치를 확인해 주세요.", no_store=True)

    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.", no_store=True
        )
    try:
        with open_mysql() as connection:
            rows = list_mysql_jobs(
                connection,
                str(hid),
                graph=graph,
                status=status,
                before=before,
                limit=limit + 1,
                include_monthly_reports=user is not None and user.is_parent_in(str(hid)),
            )
    except (MySQLError, OSError):
        logger.exception("job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)

    items = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        timestamp = last["created_at"].replace(tzinfo=None).isoformat(timespec="microseconds")
        next_cursor = f"{timestamp}|{last['job_id']}"
    response.headers["Cache-Control"] = "no-store"
    return JobHistoryPage(items=items, next_cursor=next_cursor)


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
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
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
        if (
            summary is not None
            and summary["graph"] == "meal_record"
            and summary.get("status") == "completed"
            and (bucket := os.environ.get("ONEEAT_PHOTO_BUCKET", "").strip())
        ):
            _try_immediate_plate_cleanup(job_id, hid, bucket)
    else:
        summary = get_household_job_summary(job_ledger, job_id, hid)

    if summary is None or (
        summary["graph"] in {"monthly_report", "stock_scan", "stock_video"}
        and (user is None or not user.is_parent_in(hid))
    ):
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.", no_store=True)

    response.headers["Cache-Control"] = "no-store"
    return public_job_snapshot(summary, is_parent=user is not None and user.is_parent_in(hid))


@router.post(
    DINNER_PLAN_ROUTE,
    status_code=202,
    response_model=DinnerPlanAccepted,
    responses={
        401: {"model": ErrorResponse, "description": "로그인 필요"},
        403: {
            "model": ErrorResponse,
            "description": "서비스 이용 동의 필요 또는 당일 도전 쉬기 권한 없음",
        },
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

    if request.skip_challenge_today and not user.is_parent_in(hid):
        return api_error(403, "FORBIDDEN", "이 작업의 도전 설정을 바꿀 권한이 없습니다.")

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.")

    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.")

    payload = request.model_dump(
        mode="json",
        exclude_none=True,
        exclude=set() if request.skip_challenge_today else {"skip_challenge_today"},
    )

    def prepare_new_job(connection):
        with closing(connection.cursor()) as cursor:
            require_service_consent(cursor, hid, lock=True)
        return payload

    try:
        with open_mysql() as connection:
            job_id, created = create_job_once(
                connection,
                household_id=hid,
                created_by=user.user_id,
                request_path=DINNER_PLAN_ROUTE,
                idempotency_key=request_key,
                graph="dinner_plan",
                request_payload=payload,
                prepare_new_job=prepare_new_job,
            )
    except ServiceConsentRequired:
        return api_error(
            403, "SERVICE_CONSENT_REQUIRED", "서비스 이용 동의가 필요합니다.", no_store=True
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
