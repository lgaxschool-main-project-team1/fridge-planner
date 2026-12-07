"""Team-mock oven capabilities and approved-plan preheat requests."""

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
from app.db.idempotency import claim_request_key, save_request_result

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}")
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
PREHEAT_PATH = "/v1/households/{hid}/dinner-plans/{plan_id}/oven-preheat"


class OvenCapability(BaseModel):
    preheat_supported: Literal[True] = True
    source: Literal["team_mock"] = "team_mock"


class Appliances(BaseModel):
    oven: OvenCapability


class PreheatResult(BaseModel):
    preheat_id: UUID
    plan_id: UUID
    status: Literal["simulated"] = "simulated"
    source: Literal["team_mock"] = "team_mock"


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
    return Appliances(oven=OvenCapability())


class PlanNotFound(Exception):
    pass


class PlanNotApproved(Exception):
    pass


class PreheatKeyConflict(Exception):
    pass


def _simulate_preheat(user_id: str, household_id: str, plan_id: UUID, key: UUID) -> PreheatResult:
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
                    cursor.execute(
                        "SELECT JSON_UNQUOTE(JSON_EXTRACT(result, '$.status')) "
                        "FROM dinner_plan WHERE household_id = %s AND id = %s",
                        (household_id, str(plan_id)),
                    )
                    row = cursor.fetchone()
                    if row is None:
                        raise PlanNotFound
                    if row[0] != "approved":
                        raise PlanNotApproved
                    result = PreheatResult(preheat_id=uuid4(), plan_id=plan_id)
                    save_request_result(cursor, scope, result.model_dump(mode="json"))
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return result


@router.post(
    "/dinner-plans/{plan_id}/oven-preheat",
    response_model=PreheatResult,
    responses=documented_errors(401, 403, 404, 409, 503),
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
        result = _simulate_preheat(user.user_id, str(hid), plan_id, key)
    except PlanNotFound:
        return api_error(404, "DINNER_PLAN_NOT_FOUND", "계획을 찾을 수 없습니다.", no_store=True)
    except PlanNotApproved:
        return api_error(
            409, "OVEN_PLAN_NOT_APPROVED", "승인된 계획을 확인해 주세요.", no_store=True
        )
    except PreheatKeyConflict:
        return api_error(409, "IDEMPOTENCY_CONFLICT", "요청 키를 확인해 주세요.", no_store=True)
    except (MySQLError, ValueError, OSError):
        logger.error("Mock oven preheat store unavailable")
        return api_error(
            503, "OVEN_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
        )
    response.headers["Cache-Control"] = "no-store"
    return result
