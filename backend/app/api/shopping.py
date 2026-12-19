"""Read and update shopping items derived from an approved dinner plan."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, computed_field
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db import shopping
from app.db.connection import open_mysql
from app.planning.measures import household_reading

router = APIRouter(prefix="/v1/households/{hid}/shopping-list")
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]


class ShoppingItem(BaseModel):
    item_id: UUID
    plan_id: UUID
    ingredient_id: str
    name: str
    unit: str
    need_min: float | None
    need_max: float | None
    purchased: bool
    version: int
    created_at: AwareDatetime

    @computed_field
    @property
    def display_amount(self) -> str | None:
        """The same kitchen wording as the recipe screen; None shows the amount as is."""
        return household_reading(self.name, self.unit, self.need_min, self.need_max)


class ShoppingPage(BaseModel):
    items: list[ShoppingItem]
    next_cursor: str | None


class PurchaseUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purchased: Annotated[bool, Field(strict=True)]
    expected_version: Annotated[int, Field(strict=True, ge=1, le=2**32 - 1)]


class PartnerLink(BaseModel):
    request_id: UUID
    source: Literal["partner_mock"] = "partner_mock"
    is_partner: Literal[True] = True
    url: Literal["https://example.com/"] = "https://example.com/"


def _access_error(
    user: AuthenticatedUser | None, hid: UUID, *, parent=False
) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    if parent and not user.is_parent_in(str(hid)):
        return api_error(403, "FORBIDDEN", "부모만 장보기를 변경할 수 있습니다.", no_store=True)
    return None


def _store_error() -> JSONResponse:
    return api_error(
        503, "SHOPPING_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _not_found() -> JSONResponse:
    return api_error(
        404, "SHOPPING_ITEM_NOT_FOUND", "장보기 항목을 찾을 수 없습니다.", no_store=True
    )


@router.get("", response_model=ShoppingPage, responses=documented_errors(401, 404, 503))
def get_shopping(
    hid: UUID,
    response: Response,
    user: User,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=63)] = None,
) -> ShoppingPage | JSONResponse:
    if (error := _access_error(user, hid)) is not None:
        return error
    before = None
    if cursor is not None:
        try:
            timestamp, item_id = cursor.split("|")
            created = datetime.fromisoformat(timestamp)
            if (
                created.tzinfo is not None
                or created.isoformat(timespec="microseconds") != timestamp
                or str(UUID(item_id)) != item_id
            ):
                raise ValueError
            before = (created, item_id)
        except ValueError:
            return api_error(422, "INVALID_CURSOR", "조회 위치를 확인해 주세요.", no_store=True)
    try:
        with open_mysql() as connection:
            rows = shopping.list_items(connection, str(hid), before=before, limit=limit + 1)
    except (MySQLError, OSError):
        return _store_error()
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        timestamp = last["created_at"].replace(tzinfo=None).isoformat(timespec="microseconds")
        next_cursor = f"{timestamp}|{last['item_id']}"
    response.headers["Cache-Control"] = "no-store"
    return ShoppingPage(items=rows[:limit], next_cursor=next_cursor)


@router.patch(
    "/{item_id}", response_model=ShoppingItem, responses=documented_errors(401, 403, 404, 409, 503)
)
def change_purchase(
    hid: UUID, item_id: UUID, request: PurchaseUpdate, response: Response, user: User
) -> ShoppingItem | JSONResponse:
    if (error := _access_error(user, hid, parent=True)) is not None:
        return error
    try:
        with open_mysql() as connection:
            item = shopping.update_item(
                connection,
                str(hid),
                str(item_id),
                purchased=request.purchased,
                expected_version=request.expected_version,
            )
    except shopping.ItemNotFound:
        return _not_found()
    except shopping.VersionConflict:
        return api_error(
            409, "VERSION_CONFLICT", "장보기 목록을 다시 조회해 주세요.", no_store=True
        )
    except (MySQLError, OSError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return ShoppingItem(**item)


@router.post(
    "/{item_id}/partner-link",
    response_model=PartnerLink,
    responses=documented_errors(401, 403, 404, 503),
)
def prepare_partner_link(
    hid: UUID, item_id: UUID, response: Response, user: User
) -> PartnerLink | JSONResponse:
    if (error := _access_error(user, hid, parent=True)) is not None:
        return error
    try:
        with open_mysql() as connection:
            event_id = shopping.request_partner_link(connection, str(hid), str(item_id))
    except shopping.ItemNotFound:
        return _not_found()
    except shopping.PartnerConsentRequired:
        return api_error(
            403, "PARTNER_CONSENT_REQUIRED", "제휴 표시 동의가 필요합니다.", no_store=True
        )
    except (MySQLError, OSError):
        return _store_error()
    response.headers["Cache-Control"] = "no-store"
    return PartnerLink(request_id=UUID(event_id))
