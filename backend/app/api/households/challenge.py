"""Parent-facing challenge settings and reviewed choices."""

from contextlib import closing
from datetime import date, datetime
from functools import lru_cache
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.challenge import (
    ChallengeForbidden,
    ChallengeUnavailable,
    ChallengeVersionConflict,
    challenge_status,
    read_challenge,
    save_challenge,
)
from app.db.households.profiles import read_profile_menu_conditions, read_recommendation_child_ids
from app.jobs.creation import IdempotencyConflict
from app.planning.catalog import load_dinner_catalog
from app.planning.menu_tools import R3MenuTools

router = APIRouter(prefix="/v1/households/{hid}/challenge", tags=["households"])
share_router = APIRouter(prefix="/v1/households/{hid}/challenges", tags=["households"])
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
KST = ZoneInfo("Asia/Seoul")


class ChallengeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vegetable: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    expected_version: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]


class ChallengeSettings(BaseModel):
    challenge_id: UUID
    vegetable: str
    start_date: date
    previous_vegetables: list[str]
    version: int


class ChallengeStatus(BaseModel):
    status: str
    vegetable: str | None
    menu_id: str | None


class VegetableOption(BaseModel):
    ingredient_id: str
    vegetable: str
    menu_ids: list[str]
    selectable: bool
    reason: str | None


class ChallengeOptions(BaseModel):
    status: str
    total: int
    items: list[VegetableOption]
    next_offset: int | None
    hidden: list[str]


class ChallengeOverview(BaseModel):
    current: ChallengeSettings | None
    version: int
    challenge_status: ChallengeStatus
    options: ChallengeOptions


@lru_cache(maxsize=1)
def _tools() -> R3MenuTools:
    # Same pool as the Worker's dinner recommendation (ONEEAT_DINNER_REVIEWED_MENUS).
    return R3MenuTools(load_dinner_catalog())


def _access_error(hid: UUID, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if not user.is_parent_in(str(hid)):
        return api_error(403, "FORBIDDEN", "부모만 도전 설정을 관리할 수 있습니다.", no_store=True)
    return None


def _store_error() -> JSONResponse:
    return api_error(
        503, "CHALLENGE_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


@router.get("", response_model=ChallengeOverview, responses=documented_errors(401, 403, 404, 503))
def get_challenge(
    hid: UUID,
    user: User,
    response: Response,
    query: Annotated[str | None, Query(max_length=100)] = None,
    offset: Annotated[int, Query(ge=0, le=2**31 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> ChallengeOverview | JSONResponse:
    if (error := _access_error(hid, user)) is not None:
        return error
    try:
        tools = _tools()
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            current = read_challenge(cursor, str(hid))
            conditions = read_profile_menu_conditions(connection, household_id=str(hid))
        overview = ChallengeOverview(
            current=_settings(hid, current) if current else None,
            version=current["version"] if current else 0,
            challenge_status=challenge_status(tools, conditions, current, datetime.now(KST).date()),
            options=tools.challenge_vegetables(conditions, query=query, offset=offset, limit=limit),
        )
    except (MySQLError, OSError, ValueError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return overview


@router.put(
    "",
    response_model=ChallengeSettings,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def put_challenge(
    hid: UUID,
    request: ChallengeUpdate,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ChallengeSettings | JSONResponse:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if (error := _access_error(hid, user)) is not None:
        return error
    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    try:
        with open_mysql() as connection:
            saved = save_challenge(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                request_key=request_key,
                expected_version=request.expected_version,
                vegetable=request.vegetable,
                today=datetime.now(KST).date(),
                tools=_tools(),
            )
    except ChallengeForbidden:
        return api_error(403, "FORBIDDEN", "부모만 도전 설정을 관리할 수 있습니다.", no_store=True)
    except ChallengeVersionConflict:
        return api_error(
            409, "VERSION_CONFLICT", "최신 도전 설정을 다시 조회해 주세요.", no_store=True
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except ChallengeUnavailable:
        return api_error(
            422,
            "CHALLENGE_UNAVAILABLE",
            "지금은 이 채소를 도전으로 선택할 수 없습니다.",
            no_store=True,
        )
    except (MySQLError, OSError, ValueError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return _settings(hid, saved)


def _settings(hid: UUID, current: dict) -> ChallengeSettings:
    challenge_id = uuid5(NAMESPACE_URL, f"oneeat:challenge:{hid}:{current['version']}")
    return ChallengeSettings(challenge_id=challenge_id, **current)


class ChallengeShareCard(BaseModel):
    title: str
    vegetable: str
    tasted_days: int


@share_router.post(
    "/{challenge_id}/share-card",
    response_model=ChallengeShareCard,
    responses=documented_errors(401, 403, 404, 500, 503),
)
def prepare_share_card(
    hid: UUID, challenge_id: UUID, response: Response, user: User
) -> ChallengeShareCard | JSONResponse:
    if (error := _access_error(hid, user)) is not None:
        return error
    try:
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            connection.begin()
            try:
                current = read_challenge(cursor, str(hid))
                if current is None or _settings(hid, current).challenge_id != challenge_id:
                    return api_error(
                        404, "CHALLENGE_NOT_FOUND", "현재 도전을 찾을 수 없습니다.", no_store=True
                    )
                vegetable = current["vegetable"]
                try:
                    child_ids = read_recommendation_child_ids(connection, household_id=str(hid))
                except (KeyError, TypeError, ValueError):
                    return api_error(
                        500,
                        "CHALLENGE_PROFILE_INVALID",
                        "공유 카드에 사용할 가족 정보를 읽을 수 없습니다.",
                        no_store=True,
                    )
                count = 0
                if child_ids:
                    cursor.execute(
                        """
                        SELECT COUNT(DISTINCT meal_date)
                        FROM meal_record
                        WHERE household_id = %s AND meal_date BETWEEN %s AND %s
                          AND child_id IN %s
                          AND JSON_UNQUOTE(JSON_EXTRACT(record, '$.status')) = 'confirmed'
                          AND JSON_EXTRACT(record, '$.tasted_knowingly') = CAST('true' AS JSON)
                          AND JSON_UNQUOTE(JSON_EXTRACT(record, '$.vegetable')) = %s
                        """,
                        (
                            str(hid),
                            current["start_date"],
                            datetime.now(KST).date(),
                            tuple(child_ids),
                            vegetable,
                        ),
                    )
                    (count,) = cursor.fetchone()
            finally:
                connection.rollback()
    except (MySQLError, OSError, ValueError):
        return _store_error()

    response.headers["Cache-Control"] = "no-store"
    return ChallengeShareCard(title="원잇 채소 한 입 도전", vegetable=vegetable, tasted_days=count)
