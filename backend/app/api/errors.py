from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def api_error(
    status_code: int,
    code: str,
    message: str,
    *,
    no_store: bool = False,
) -> JSONResponse:
    headers = {}
    if status_code == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if no_store:
        headers["Cache-Control"] = "no-store"

    return JSONResponse(
        status_code=status_code,
        headers=headers,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": str(uuid4()),
            }
        },
    )


async def request_validation_error_handler(
    _request: Request,
    _error: RequestValidationError,
) -> JSONResponse:
    return api_error(
        422,
        "VALIDATION_ERROR",
        "요청 형식을 확인해 주세요.",
        no_store=True,
    )
