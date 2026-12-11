"""Parent-facing registration for current ingredient availability."""

import logging
import os
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from typing import Annotated, Literal
from unicodedata import normalize
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.consents import ServiceConsentRequired, require_service_consent
from app.db.households.images import read_stored_fridge_key
from app.db.households.profiles import ProfileForbidden, ProfileNotFound
from app.db.households.stock import (
    RecipeStockUseUnavailable,
    StockEntry,
    StockVersionConflict,
    apply_recipe_stock_use,
    read_recipe_stock_use,
    read_stock,
    write_stock,
)
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.dispatch import publish_job
from app.planning.catalog import load_catalog

router = APIRouter(prefix="/v1/households/{hid}/stock", tags=["households"])
logger = logging.getLogger(__name__)
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
IngredientId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]


Unit = Literal["g", "개"]


class StockQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
    unit: Unit

    @model_validator(mode="after")
    def whole_counts(self):
        if self.unit == "개" and self.value != self.value.to_integral_value():
            raise ValueError("stock counts must be whole numbers")
        return self


class StockUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: Annotated[bool, Field(strict=True)]
    expected_version: Annotated[int, Field(strict=True, ge=0, lt=2**63 - 1)]
    quantity: StockQuantity | None = None

    @model_validator(mode="after")
    def amount_requires_presence(self):
        if self.quantity is not None and not self.present:
            raise ValueError("stock quantity requires present")
        return self


class IngredientOption(BaseModel):
    ingredient_id: str
    name: str


class StockItem(IngredientOption):
    present: bool
    checked_at: datetime
    version: int
    origin: Literal["parent"]
    state: Literal["recent", "stale", "estimated"]
    quantity: float | None = None
    quantity_unit: Unit | None = None
    quantity_checked_at: datetime | None = None
    quantity_estimated: bool = False


class StockDeduction(BaseModel):
    ingredient_id: str
    unit: Unit
    used: float
    remaining: float


class RecipeUseConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: Annotated[bool, Field(strict=True)]

    @model_validator(mode="after")
    def require_confirmation(self):
        if not self.confirmed:
            raise ValueError("recipe stock use requires confirmation")
        return self


class RecipeUseReceipt(BaseModel):
    plan_id: UUID
    deductions: list[StockDeduction]


class StockScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_id: UUID


class StockScanAccepted(BaseModel):
    job_id: UUID
    status: Literal["queued"] = "queued"


class StockList(BaseModel):
    stock_status: Literal["ok", "empty"]
    items: list[StockItem]


@cache
def _ingredient_names() -> dict[str, str]:
    return {
        ingredient_id: item["name"]
        for ingredient_id, item in load_catalog(include_imported=True).ingredients.items()
    }


def _name_key(name: str) -> str:
    return "".join(normalize("NFKC", name).casefold().split())


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return _not_found()
    if not user.is_parent_in(household_id):
        return _parent_required()
    return None


def _not_found() -> JSONResponse:
    return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)


def _parent_required() -> JSONResponse:
    return api_error(403, "FORBIDDEN", "부모만 등록 재고를 관리할 수 있습니다.", no_store=True)


def _unavailable() -> JSONResponse:
    logger.warning("Household stock store unavailable")
    return api_error(
        503, "STOCK_STORE_UNAVAILABLE", "등록 재고를 불러오지 못했어요.", no_store=True
    )


def _item(entry: StockEntry, names: dict[str, str], now: datetime) -> StockItem:
    return StockItem(
        ingredient_id=entry.ingredient_id,
        name=names.get(entry.ingredient_id, entry.ingredient_id),
        present=entry.present,
        checked_at=entry.checked_at,
        version=entry.version,
        origin=entry.origin,
        state=entry.state_at(now),
        quantity=float(entry.quantity) if entry.quantity is not None else None,
        quantity_unit=entry.quantity_unit,
        quantity_checked_at=entry.quantity_checked_at,
        quantity_estimated=entry.quantity_estimated,
    )


@router.get("", response_model=StockList, responses=documented_errors(401, 403, 404, 503))
def list_stock(hid: UUID, response: Response, user: User) -> StockList | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            entries = read_stock(connection, str(hid))
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    names, now = _ingredient_names(), datetime.now(UTC)
    response.headers["Cache-Control"] = "no-store"
    return StockList(
        stock_status="ok" if entries else "empty",
        items=[_item(entry, names, now) for entry in entries],
    )


@router.get(
    "/ingredients",
    response_model=list[IngredientOption],
    responses=documented_errors(401, 403, 404),
)
def search_stock_ingredients(
    hid: UUID,
    response: Response,
    user: User,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[IngredientOption] | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    query = _name_key(q)
    matched = [
        IngredientOption(ingredient_id=ingredient_id, name=name)
        for ingredient_id, name in _ingredient_names().items()
        if query and query in _name_key(name)
    ]
    matched.sort(
        key=lambda option: (_name_key(option.name) != query, option.name, option.ingredient_id)
    )
    response.headers["Cache-Control"] = "no-store"
    return matched[:limit]


def _plan_not_found():
    return api_error(404, "PLAN_NOT_FOUND", "저녁 계획을 찾을 수 없어요.", no_store=True)


@router.get(
    "/recipe-use/{plan_id}",
    response_model=RecipeUseReceipt | None,
    responses=documented_errors(401, 403, 404, 503),
)
def get_recipe_stock_use(hid: UUID, plan_id: UUID, response: Response, user: User):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            receipt = read_recipe_stock_use(connection, str(hid), str(plan_id))
    except ProfileNotFound:
        return _plan_not_found()
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return receipt


@router.put(
    "/recipe-use/{plan_id}",
    response_model=RecipeUseReceipt,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def confirm_recipe_stock_use(
    hid: UUID, plan_id: UUID, confirmation: RecipeUseConfirm, response: Response, user: User
):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            receipt = apply_recipe_stock_use(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                plan_id=str(plan_id),
                today=datetime.now(ZoneInfo("Asia/Seoul")).date(),
            )
    except ProfileNotFound:
        return _plan_not_found()
    except ProfileForbidden:
        return _parent_required()
    except RecipeStockUseUnavailable:
        return api_error(
            409,
            "RECIPE_STOCK_USE_UNAVAILABLE",
            "오늘 승인한 조리 계획의 사용량만 반영할 수 있어요.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return receipt


@router.put(
    "/{ingredient_id}",
    response_model=StockItem,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def update_stock(
    hid: UUID, ingredient_id: IngredientId, request: StockUpdate, response: Response, user: User
) -> StockItem | JSONResponse:
    if error := _access_error(str(hid), user):
        return error
    names = _ingredient_names()
    if ingredient_id not in names:
        return api_error(404, "INGREDIENT_NOT_FOUND", "재료를 찾을 수 없습니다.", no_store=True)
    try:
        with open_mysql() as connection:
            entry = write_stock(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                ingredient_id=ingredient_id,
                present=request.present,
                expected_version=request.expected_version,
                **(
                    {"amount": (request.quantity.value, request.quantity.unit)}
                    if request.quantity
                    else {}
                ),
            )
    except ProfileNotFound:
        return _not_found()
    except ProfileForbidden:
        return _parent_required()
    except StockVersionConflict:
        return api_error(409, "VERSION_CONFLICT", "등록 재고를 다시 조회해 주세요.", no_store=True)
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return _item(entry, names, datetime.now(UTC))


STOCK_SCAN_ROUTE = "/v1/households/{hid}/stock/scans"


@router.post(
    "/scans",
    status_code=202,
    response_model=StockScanAccepted,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def start_stock_scan(
    hid: UUID,
    request: StockScanRequest,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> StockScanAccepted | JSONResponse:
    """Read one stored fridge photo for ingredient suggestions (#329, parent only).

    The job only suggests names; stock changes when the parent saves each
    ingredient with ``PUT /stock/{ingredient_id}``.
    """
    if error := _access_error(str(hid), user):
        return error
    assert user is not None
    # A0 photo registration is off for the 12/14 demo (#352, #338 p.38). Off reads as
    # "no such route" so the app hides nothing it can still reach.
    if os.environ.get("ONEEAT_STOCK_SCAN", "").strip().lower() != "on":
        return api_error(404, "NOT_FOUND", "요청한 경로를 찾을 수 없습니다.", no_store=True)
    try:
        request_key = UUID(idempotency_key or "")
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )
    if os.environ.get("ONEEAT_JOB_READER") != "mysql":
        return api_error(
            503, "JOB_STORE_UNAVAILABLE", "작업 저장소를 사용할 수 없습니다.", no_store=True
        )
    payload = {"image_id": str(request.image_id)}

    def prepare_new_job(connection):
        # Same gate as the dinner plan start: no new photo job without service consent
        # (#362). The Worker checks again before reading the photo.
        with closing(connection.cursor()) as cursor:
            require_service_consent(cursor, str(hid), lock=True)
        return payload

    try:
        with open_mysql() as connection:
            if (
                read_stored_fridge_key(connection, household_id=hid, image_id=request.image_id)
                is None
            ):
                return api_error(
                    404, "IMAGE_NOT_FOUND", "냉장고 사진을 찾을 수 없습니다.", no_store=True
                )
            job_id, created = create_job_once(
                connection,
                household_id=str(hid),
                created_by=user.user_id,
                request_path=STOCK_SCAN_ROUTE,
                idempotency_key=request_key,
                graph="stock_scan",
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
            no_store=True,
        )
    except (MySQLError, OSError):
        logger.exception("Stock scan job store unavailable")
        return api_error(503, "JOB_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True)
    if created:
        try:
            publish_job(job_id)
        except Exception as error:
            # The queued job is committed; dispatch recovery republishes it.
            logger.warning(
                "stock scan dispatch deferred job_id=%s exception_type=%s",
                job_id,
                type(error).__name__,
            )
    response.headers["Cache-Control"] = "no-store"
    return StockScanAccepted(job_id=UUID(job_id))
