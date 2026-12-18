"""Team mock of LG ThinQ Connect's device API for one oven per household.

This is NOT an LG service and controls no appliance. It answers ``control`` and ``state``
in LG's published format so ``app/tools/thinq_oven.py`` makes a real HTTP request. Callers
without this process's own token get the same 404 as an unknown path.

``ONEEAT_THINQ_MOCK_FAULT`` rehearses failures: a ThinQ error code such as ``2301``, or
``timeout``. ``ONEEAT_THINQ_MOCK_PREHEAT_SECONDS`` sets the pretend preheat time.
"""

import asyncio
import os
import secrets
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.tools.thinq_oven import LOCATION, MOCK_PREFIX, MOCK_TOKEN, TIMEOUT_SECONDS

MESSAGES = {
    "1101": "Missing parameters",
    "1102": "Unacceptable parameters",
    "2301": "Command not supported in REMOTE_OFF",
}
STATE_TTL_SECONDS = 3600

# device ID -> monotonic time of the last accepted preheat command
_preheat_started: dict[str, float] = {}


def _only_this_server(request: Request) -> None:
    given = request.headers.get("Authorization", "").encode()
    if not secrets.compare_digest(given, f"Bearer {MOCK_TOKEN}".encode()):
        raise HTTPException(404)


router = APIRouter(
    prefix=MOCK_PREFIX, include_in_schema=False, dependencies=[Depends(_only_this_server)]
)


def _envelope(request: Request, **content: Any) -> dict[str, Any]:
    return {
        "messageId": request.headers.get("x-message-id", ""),
        "timestamp": datetime.now(UTC).replace(tzinfo=None).isoformat(),
        **content,
    }


def _error(request: Request, code: str) -> JSONResponse:
    error = {"code": code, "message": MESSAGES.get(code, "Team mock error")}
    return JSONResponse(_envelope(request, error=error), status_code=400)


async def _fault(request: Request) -> JSONResponse | None:
    if any(
        not request.headers.get(name)
        for name in ("x-message-id", "x-country", "x-client-id", "x-api-key")
    ):
        return _error(request, "1101")
    fault = os.environ.get("ONEEAT_THINQ_MOCK_FAULT", "")
    if fault == "timeout":
        await asyncio.sleep(TIMEOUT_SECONDS + 1)
    return _error(request, fault) if fault else None


@router.post("/devices/{device_id}/control", response_model=None)
async def control(
    device_id: str, request: Request, command: dict[str, Any] = Body()
) -> dict[str, Any] | JSONResponse:
    if error := await _fault(request):
        return error
    if command != {
        "location": {"locationName": LOCATION},
        "operation": {"ovenOperationMode": "PREHEATING"},
    }:
        return _error(request, "1102")
    now = time.monotonic()
    for old in [d for d, at in _preheat_started.items() if now - at > STATE_TTL_SECONDS]:
        del _preheat_started[old]
    _preheat_started[device_id] = now
    return _envelope(request, response={})


@router.get("/devices/{device_id}/state", response_model=None)
async def state(device_id: str, request: Request) -> dict[str, Any] | JSONResponse:
    if error := await _fault(request):
        return error
    started = _preheat_started.get(device_id)
    elapsed = STATE_TTL_SECONDS + 1 if started is None else time.monotonic() - started
    if elapsed > STATE_TTL_SECONDS:
        current = "INITIAL"
    elif elapsed < float(os.environ.get("ONEEAT_THINQ_MOCK_PREHEAT_SECONDS") or 60):
        current = "PREHEATING"
    else:
        current = "PREHEATING_IS_DONE"
    return _envelope(
        request,
        response=[
            {
                "location": {"locationName": LOCATION},
                "runState": {"currentState": current},
                "remoteControlEnable": {"remoteControlEnabled": True},
            }
        ],
    )
