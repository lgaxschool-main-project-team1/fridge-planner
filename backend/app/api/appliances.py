"""Oven capabilities, preheat requests for an approved plan, and the oven's current state.

The oven itself is the team mock unless the server is pointed at LG ThinQ; every response
says which one in ``source``.
"""

import logging
from contextlib import closing
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.dinner_plans import read_dinner_plan
from app.db.idempotency import claim_request_key, save_request_result
from app.planning.oven_menus import plan_uses_oven
from app.tools.thinq_oven import (
    OvenError,
    OvenRemoteControlOff,
    OvenSource,
    OvenStateConflict,
    OvenTimeout,
    oven_source,
    read_oven_state,
    start_preheat,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}")
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
PREHEAT_PATH = "/v1/households/{hid}/dinner-plans/{plan_id}/oven-preheat"


class OvenCapability(BaseModel):
    preheat_supported: Literal[True] = True
    source: OvenSource


class OvenState(BaseModel):
    """``state`` is LG's ``runState.currentState`` value as received."""

    state: str
    source: OvenSource


class Appliances(BaseModel):
    oven: OvenCapability


class PreheatResult(BaseModel):
    preheat_id: UUID
    plan_id: UUID
    # "requested": the oven accepted the command over HTTP; progress is read from its state.
    # "simulated": receipts saved before the app was connected, still replayed for their key.
    status: Literal["requested", "simulated"]
    source: OvenSource


def _access_error(user: AuthenticatedUser | None, hid: UUID) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    return None


@router.get("/appliances", response_model=Appliances, responses=documented_errors(401, 404))
def get_appliances(hid: UUID, response: Response, user: User) -> Appliances | JSONResponse:
    if (error := _access_error(user, hid)) is not None:
        return error
    response.headers["Cache-Control"] = "no-store"
    return Appliances(oven=OvenCapability(source=oven_source()))


def _oven_error(error: OvenError) -> JSONResponse:
    logger.warning("oven call failed source=%s code=%s", oven_source(), error.code)
    if isinstance(error, OvenTimeout):
        return api_error(
            504,
            "OVEN_TIMEOUT",
            "오븐이 제때 응답하지 않았어요. 다시 시도해 주세요.",
            no_store=True,
        )
    if isinstance(error, OvenRemoteControlOff):
        return api_error(
            409,
            "OVEN_REMOTE_CONTROL_OFF",
            "오븐의 원격 제어가 꺼져 있어요. 오븐에서 켠 뒤 다시 시도해 주세요.",
            no_store=True,
        )
    if isinstance(error, OvenStateConflict):
        return api_error(
            409,
            "OVEN_STATE_CONFLICT",
            "지금은 오븐을 예열할 수 없어요. 오븐 상태를 확인해 주세요.",
            no_store=True,
        )
    return api_error(
        503,
        "OVEN_UNAVAILABLE",
        "오븐에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.",
        no_store=True,
    )


@router.get(
    "/appliances/oven",
    response_model=OvenState,
    responses=documented_errors(401, 404, 409, 503, 504),
)
def get_oven_state(hid: UUID, response: Response, user: User) -> OvenState | JSONResponse:
    if (error := _access_error(user, hid)) is not None:
        return error
    try:
        state = read_oven_state(str(hid))
    except OvenError as failure:
        return _oven_error(failure)
    response.headers["Cache-Control"] = "no-store"
    return OvenState(state=state, source=oven_source())


class PlanNotFound(Exception):
    pass


class PlanNotApproved(Exception):
    pass


class PlanWithoutOven(Exception):
    pass


class PreheatKeyConflict(Exception):
    pass


def _request_preheat(user_id: str, household_id: str, plan_id: UUID, key: UUID) -> PreheatResult:
    """Send one preheat command per request key.

    The command runs while the key's row is locked, so a double tap waits and replays the
    first result. A failed call rolls the key back and the same key can be sent again. The
    lock lasts at most the oven timeout and covers this key only.
    """
    scope = (user_id, household_id, PREHEAT_PATH, str(key))
    fingerprint = sha256(plan_id.bytes).digest()
    with open_mysql() as connection:
        connection.begin()
        try:
            with closing(connection.cursor()) as cursor:
                stored_hash, saved = claim_request_key(cursor, scope, fingerprint)
                if stored_hash != fingerprint:
                    raise PreheatKeyConflict
                if saved is not None:
                    result = PreheatResult.model_validate_json(saved)
                else:
                    plan = read_dinner_plan(connection, household_id, str(plan_id))
                    if plan is None:
                        raise PlanNotFound
                    if plan.get("status") != "approved":
                        raise PlanNotApproved
                    if not plan_uses_oven(plan):
                        raise PlanWithoutOven
                    start_preheat(household_id)
                    result = PreheatResult(
                        preheat_id=uuid4(),
                        plan_id=plan_id,
                        status="requested",
                        source=oven_source(),
                    )
                    save_request_result(cursor, scope, result.model_dump(mode="json"))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return result


@router.post(
    "/dinner-plans/{plan_id}/oven-preheat",
    response_model=PreheatResult,
    responses=documented_errors(401, 403, 404, 409, 503, 504),
)
def preheat(
    hid: UUID,
    plan_id: UUID,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> PreheatResult | JSONResponse:
    if (error := _access_error(user, hid)) is not None:
        return error
    assert user is not None
    if not user.is_parent_in(str(hid)):
        return api_error(403, "FORBIDDEN", "부모만 예열을 요청할 수 있습니다.", no_store=True)
    try:
        key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    try:
        result = _request_preheat(user.user_id, str(hid), plan_id, key)
    except PlanNotFound:
        return api_error(404, "DINNER_PLAN_NOT_FOUND", "계획을 찾을 수 없습니다.", no_store=True)
    except PlanNotApproved:
        return api_error(
            409, "OVEN_PLAN_NOT_APPROVED", "승인된 계획을 확인해 주세요.", no_store=True
        )
    except PlanWithoutOven:
        return api_error(409, "OVEN_NOT_USED", "오븐을 쓰지 않는 메뉴예요.", no_store=True)
    except OvenError as failure:
        return _oven_error(failure)
    except PreheatKeyConflict:
        return api_error(409, "IDEMPOTENCY_CONFLICT", "요청 키를 확인해 주세요.", no_store=True)
    except (MySQLError, ValueError, OSError):
        logger.error("Oven preheat store unavailable")
        return api_error(
            503, "OVEN_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    response.headers["Cache-Control"] = "no-store"
    return result
