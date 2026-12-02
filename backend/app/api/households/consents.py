import logging
from dataclasses import asdict
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.consents import (
    ConsentChoices,
    HouseholdConsentForbidden,
    HouseholdConsentNotFound,
    HouseholdConsentVersionConflict,
    read_household_consents,
    update_household_consents,
)

router = APIRouter(prefix="/v1", tags=["households"])
logger = logging.getLogger(__name__)


class ConsentValues(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_use: StrictBool
    allergy_sensitive_data: StrictBool
    product_improvement: StrictBool
    partner_display: StrictBool


class ConsentUpdate(ConsentValues):
    expected_version: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]


class ConsentResponse(ConsentValues):
    household_id: str
    version: int


def _consent_store_unavailable(error: Exception) -> JSONResponse:
    mysql_code = error.args[0] if isinstance(error, MySQLError) and error.args else None
    logger.error(
        "household consent store unavailable exception_type=%s mysql_code=%s",
        type(error).__name__,
        mysql_code if type(mysql_code) is int else None,
    )
    return api_error(503, "CONSENT_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)


@router.get(
    "/households/{hid}/consents",
    response_model=ConsentResponse,
    responses=documented_errors(401, 404, 503),
)
def get_consents(
    hid: UUID,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ConsentResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    household_id = str(hid)
    try:
        with open_mysql() as connection:
            state = read_household_consents(
                connection, household_id=household_id, user_id=user.user_id
            )
    except HouseholdConsentNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        return _consent_store_unavailable(error)

    response.headers["Cache-Control"] = "no-store"
    return ConsentResponse(
        household_id=household_id, version=state.version, **asdict(state.choices)
    )


@router.put(
    "/households/{hid}/consents",
    response_model=ConsentResponse,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def put_consents(
    hid: UUID,
    request: ConsentUpdate,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)],
) -> ConsentResponse | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)

    household_id = str(hid)
    try:
        with open_mysql() as connection:
            state = update_household_consents(
                connection,
                household_id=household_id,
                user_id=user.user_id,
                expected_version=request.expected_version,
                choices=ConsentChoices(**request.model_dump(exclude={"expected_version"})),
            )
    except HouseholdConsentNotFound:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    except HouseholdConsentForbidden:
        return api_error(403, "FORBIDDEN", "동의 상태를 변경할 권한이 없습니다.", no_store=True)
    except HouseholdConsentVersionConflict:
        return api_error(
            409,
            "VERSION_CONFLICT",
            "최신 동의 상태를 다시 조회해 주세요.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError) as error:
        return _consent_store_unavailable(error)

    response.headers["Cache-Control"] = "no-store"
    return ConsentResponse(
        household_id=household_id, version=state.version, **asdict(state.choices)
    )
