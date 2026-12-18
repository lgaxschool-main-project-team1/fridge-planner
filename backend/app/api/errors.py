import logging
from collections.abc import Mapping
from typing import TypedDict
from uuid import uuid4

from fastapi import Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.request_context import current_request_id

logger = logging.getLogger(__name__)

MAX_VALIDATION_ERROR_FIELDS = 50

ROUTING_ERRORS = {
    404: ("NOT_FOUND", "요청한 경로를 찾을 수 없습니다."),
    405: ("METHOD_NOT_ALLOWED", "이 경로에서 허용되지 않는 요청 방식입니다."),
}


ERROR_DESCRIPTIONS = {
    429: "요청 횟수 제한",
    401: "로그인 필요",
    403: "권한 부족",
    404: "리소스를 찾을 수 없음",
    409: "요청 또는 현재 상태 충돌",
    413: "요청 크기 제한 초과",
    415: "지원하지 않는 형식",
    500: "서버 오류",
    503: "서비스를 일시적으로 사용할 수 없음",
    504: "연결된 기기의 응답 시간 초과",
}


class ErrorField(TypedDict):
    loc: list[str | int]
    type: str


class ErrorFieldResponse(BaseModel):
    loc: list[str | int]
    type: str


class ErrorResponseDetail(BaseModel):
    code: str
    message: str
    request_id: str
    fields: list[ErrorFieldResponse] | None = None


class ErrorResponse(BaseModel):
    error: ErrorResponseDetail


def documented_errors(*statuses: int) -> dict[int, dict]:
    """Describe the error responses shared by the API routes."""
    responses = {
        status: {"model": ErrorResponse, "description": ERROR_DESCRIPTIONS[status]}
        for status in statuses
    }
    if 401 in responses:
        responses[401]["headers"] = {
            "WWW-Authenticate": {"schema": {"type": "string", "enum": ["Bearer"]}}
        }
    return responses


def api_error(
    status_code: int,
    code: str,
    message: str,
    *,
    no_store: bool = False,
    headers: Mapping[str, str] | None = None,
    request_id: str | None = None,
    fields: list[ErrorField] | None = None,
) -> JSONResponse:
    request_id = request_id or current_request_id.get() or str(uuid4())
    response_headers = dict(headers or {})
    response_headers["X-Request-ID"] = request_id
    if status_code == 401:
        response_headers["WWW-Authenticate"] = "Bearer"
    if no_store:
        response_headers["Cache-Control"] = "no-store"

    return JSONResponse(
        status_code=status_code,
        headers=response_headers,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id,
                **({"fields": fields} if fields is not None else {}),
            }
        },
    )


async def request_validation_error_handler(
    _request: Request,
    error: RequestValidationError,
) -> JSONResponse:
    fields: list[ErrorField] = []
    for issue in error.errors()[:MAX_VALIDATION_ERROR_FIELDS]:
        loc = list(issue["loc"])
        if issue["type"] == "extra_forbidden":
            # An unknown field name comes from the input itself.
            loc = loc[:-1]
        fields.append({"loc": loc, "type": issue["type"]})

    return api_error(
        422,
        "VALIDATION_ERROR",
        "요청 형식을 확인해 주세요.",
        no_store=True,
        fields=fields or None,
    )


async def routing_error_handler(
    request: Request,
    error: StarletteHTTPException,
) -> Response:
    routing_error = ROUTING_ERRORS.get(error.status_code)
    if routing_error is None:
        return await http_exception_handler(request, error)

    code, message = routing_error
    return api_error(error.status_code, code, message, headers=error.headers, no_store=True)


async def unexpected_error_handler(
    request: Request,
    error: Exception,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or str(uuid4())
    route = getattr(request.scope.get("route"), "path", "<unmatched>")
    logger.error(
        "Unhandled API error exception_type=%s method=%s route=%s",
        type(error).__name__,
        request.method,
        route,
        extra={"request_id": request_id},
    )
    return api_error(
        500,
        "INTERNAL_SERVER_ERROR",
        "서버에서 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.",
        no_store=True,
        request_id=request_id,
    )
