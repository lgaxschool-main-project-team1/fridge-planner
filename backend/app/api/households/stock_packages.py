"""Package-level label records and optional public product lookup."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymysql.err import MySQLError

from app.api.errors import api_error, documented_errors
from app.api.households.stock import (
    IngredientId,
    User,
    _access_error,
    _not_found,
    _parent_required,
    _unavailable,
)
from app.db.connection import open_mysql
from app.db.households.profiles import ProfileForbidden, ProfileNotFound
from app.db.households.stock import StockVersionConflict
from app.db.households.stock_packages import (
    StockIngredientNotFound,
    StockPackageEnded,
    read_stock_packages,
    write_stock_package,
)
from app.tools.food_product_lookup import (
    BARCODE_PATTERN,
    REPORT_NUMBER_PATTERN,
    FoodProductLookupUnavailable,
    LookupField,
    lookup_food_product,
)

router = APIRouter(prefix="/v1/households/{hid}/stock", tags=["households"])
Barcode = Annotated[str, Field(pattern=BARCODE_PATTERN)]
ReportNumber = Annotated[str, Field(pattern=REPORT_NUMBER_PATTERN)]


class ProductReference(BaseModel):
    report_number: str
    barcode: str | None
    product_name: str
    manufacturer: str | None
    reference_period_text: str | None


class ProductLookup(BaseModel):
    source: Literal["food_safety_korea"]
    items: list[ProductReference]
    truncated: bool


class PrintedLabel(BaseModel):
    kind: Literal["use_by", "sell_by"]
    date: date


class PrintedLabelInput(PrintedLabel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("date", mode="before")
    @classmethod
    def require_printed_date(cls, value):
        if not isinstance(value, str):
            raise ValueError("Date must be YYYY-MM-DD")
        day = date.fromisoformat(value)
        if day.isoformat() != value or day.year < 1000:
            raise ValueError("Date must be YYYY-MM-DD")
        return day


class StockPackageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: Annotated[int, Field(strict=True, ge=0, lt=2**63 - 1)]
    label: PrintedLabelInput | None
    barcode: Barcode | None = None
    report_number: ReportNumber | None = None


class StockPackage(BaseModel):
    package_id: UUID
    barcode: Barcode | None
    report_number: ReportNumber | None
    label: PrintedLabel | None
    version: int
    updated_at: datetime


def _stock_not_found() -> JSONResponse:
    return api_error(
        404, "STOCK_INGREDIENT_NOT_FOUND", "등록 재고를 찾을 수 없습니다.", no_store=True
    )


@router.get(
    "/product-lookup",
    response_model=ProductLookup,
    responses=documented_errors(401, 403, 404, 503),
)
def get_product_reference(
    hid: UUID,
    response: Response,
    user: User,
    barcode: Annotated[str | None, Query(pattern=BARCODE_PATTERN)] = None,
    report_number: Annotated[str | None, Query(pattern=REPORT_NUMBER_PATTERN)] = None,
):
    if error := _access_error(str(hid), user):
        return error
    if (barcode is None) == (report_number is None):
        return api_error(
            422,
            "INVALID_PRODUCT_LOOKUP",
            "바코드와 품목보고번호 중 하나를 입력해 주세요.",
            no_store=True,
        )
    field: LookupField = "barcode" if barcode is not None else "report_number"
    value = barcode or report_number
    assert value is not None
    try:
        found = lookup_food_product(field, value)
    except FoodProductLookupUnavailable:
        return api_error(
            503,
            "PRODUCT_LOOKUP_UNAVAILABLE",
            "상품 정보를 조회하지 못했어요. 포장지의 표시 날짜는 직접 입력할 수 있어요.",
            no_store=True,
        )
    response.headers["Cache-Control"] = "no-store"
    return found


@router.get(
    "/{ingredient_id}/packages",
    response_model=list[StockPackage],
    responses=documented_errors(401, 403, 404, 503),
)
def get_stock_packages(hid: UUID, ingredient_id: IngredientId, response: Response, user: User):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            packages = read_stock_packages(connection, str(hid), ingredient_id)
    except StockIngredientNotFound:
        return _stock_not_found()
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return packages


@router.put(
    "/{ingredient_id}/packages/{package_id}",
    response_model=StockPackage,
    responses=documented_errors(401, 403, 404, 409, 503),
)
def put_stock_package(
    hid: UUID,
    ingredient_id: IngredientId,
    package_id: UUID,
    request: StockPackageUpdate,
    response: Response,
    user: User,
):
    if error := _access_error(str(hid), user):
        return error
    try:
        with open_mysql() as connection:
            package = write_stock_package(
                connection,
                household_id=str(hid),
                user_id=user.user_id,
                ingredient_id=ingredient_id,
                package_id=str(package_id),
                expected_version=request.expected_version,
                barcode=request.barcode,
                report_number=request.report_number,
                label_kind=request.label.kind if request.label else None,
                label_date=request.label.date if request.label else None,
            )
    except ProfileNotFound:
        return _not_found()
    except ProfileForbidden:
        return _parent_required()
    except StockIngredientNotFound:
        return _stock_not_found()
    except StockVersionConflict:
        return api_error(409, "VERSION_CONFLICT", "포장 정보를 다시 조회해 주세요.", no_store=True)
    except StockPackageEnded:
        return api_error(
            409,
            "PACKAGE_ENDED",
            "다 쓴 포장으로 정리됐어요. 새 포장으로 다시 등록해 주세요.",
            no_store=True,
        )
    except (MySQLError, OSError, KeyError, ValueError):
        return _unavailable()
    response.headers["Cache-Control"] = "no-store"
    return package
