"""Accept a household response for a waiting workflow job."""

import logging
import os
from datetime import datetime, timezone
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import ErrorResponse, api_error
from app.api.job_models import JobSnapshot
from app.db.connection import open_mysql
from app.db.households.consents import ServiceConsentRequired
from app.graphs.runner import InvalidAnswer, JobForbidden
from app.jobs.creation import IdempotencyConflict
from app.jobs.dispatch import publish_job
from app.jobs.reader import is_job_id
from app.jobs.resume import (
    ResumeDeadlinePassed,
    ResumeNotFound,
    ResumeVersionConflict,
    resume_job_once,
)
from app.jobs.status import public_job_snapshot

logger = logging.getLogger(__name__)
router = APIRouter()


class JobResponseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: Annotated[int, Field(strict=True, ge=1)]
    type: Annotated[str, Field(min_length=1, max_length=64)]
    data: dict[str, Any]


@router.post(
    "/v1/households/{hid}/jobs/{job_id}/responses",
    status_code=202,
    response_model=None,
    responses={
        202: {"model": JobSnapshot},
        401: {"model": ErrorResponse, "description": "로그인 필요"},
        403: {
            "model": ErrorResponse,
            "description": "현재 단계에 응답할 권한 없음 또는 저녁 계획 서비스 이용 동의 필요",
        },
        404: {"model": ErrorResponse, "description": "작업 없음 또는 접근 권한 없음"},
        409: {"model": ErrorResponse, "description": "버전·기한·멱등성 키 충돌"},
        503: {"model": ErrorResponse, "description": "작업 저장소 사용 불가"},
    },
)
def submit_job_response(
    hid: str,
    job_id: str,
    request: JobResponseRequest,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict[str, Any] | JSONResponse:
    request_time = datetime.now(timezone.utc)
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if not is_job_id(hid) or not is_job_id(job_id):
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.", no_store=True)

    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503,
            "JOB_STORE_UNAVAILABLE",
            "작업 저장소를 사용할 수 없습니다.",
            no_store=True,
        )

    try:
        with open_mysql() as connection:
            snapshot, accepted = resume_job_once(
                connection,
                household_id=hid,
                job_id=job_id,
                actor_id=user.user_id,
                idempotency_key=request_key,
                expected_version=request.expected_version,
                confirmation_type=request.type,
                data=request.data,
                request_time=request_time,
            )
    except ResumeNotFound:
        return api_error(404, "JOB_NOT_FOUND", "작업을 찾을 수 없습니다.", no_store=True)
    except ServiceConsentRequired:
        return api_error(
            403, "SERVICE_CONSENT_REQUIRED", "서비스 이용 동의가 필요합니다.", no_store=True
        )
    except JobForbidden:
        return api_error(403, "FORBIDDEN", "이 작업에 응답할 권한이 없습니다.", no_store=True)
    except ResumeDeadlinePassed:
        return api_error(409, "DEADLINE_PASSED", "응답 기한이 지났습니다.", no_store=True)
    except ResumeVersionConflict:
        return api_error(
            409,
            "VERSION_CONFLICT",
            "최신 작업 상태를 다시 조회해 주세요.",
            no_store=True,
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except InvalidAnswer:
        return api_error(
            422,
            "INVALID_JOB_RESPONSE",
            "확인 응답 내용을 다시 확인해 주세요.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError, RuntimeError) as error:
        logger.error("job response store unavailable exception_type=%s", type(error).__name__)
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)

    if accepted:
        try:
            publish_job(job_id)
        except Exception as error:
            # The response is already committed. Recovery can republish the job ID.
            logger.warning(
                "job resume dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )

    response.headers["Cache-Control"] = "no-store"
    return public_job_snapshot(snapshot, is_parent=user.is_parent_in(hid))
