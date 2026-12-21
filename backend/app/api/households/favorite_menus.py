"""Household menu preferences, independent of family confirmation."""

import logging
from functools import cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.favorite_menus import (
    FavoriteMenuHidden,
    FavoriteMenuVersionConflict,
    read_favorite_menus,
    replace_favorite_menus,
)
from app.db.households.profiles import ProfileForbidden, ProfileNotFound
from app.planning.catalog import is_data_reviewed, load_catalog
from app.planning.display_fixes import HIDDEN

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}/favorite-menus", tags=["menus"])
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
MenuID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class FavoriteMenus(BaseModel):
    version: int
    menu_ids: list[MenuID]


class FavoriteMenusWithNames(FavoriteMenus):
    menu_names: dict[MenuID, str]


class FavoriteMenusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
    menu_ids: list[MenuID] = Field(max_length=20)

    @model_validator(mode="after")
    def forbid_duplicates(self):
        if len(set(self.menu_ids)) != len(self.menu_ids):
            raise ValueError("Favorite menu IDs must be unique")
        return self


@cache
def _reviewed_menu_ids() -> frozenset[str]:
    catalog = load_catalog(include_imported=True)
    return frozenset(
        menu["combo_id"]
        # A favorite saved before its menu was hidden must not block later saves; the store
        # refuses a hidden menu that is not a favorite yet.
        for menu in catalog.published(("candidate", "testing", "verified"), include_duplicates=True)
        if is_data_reviewed(menu)
    )


def _menu_unavailable(menu_ids: list[str], unavailable: set[str]) -> JSONResponse:
    return api_error(
        422,
        "FAVORITE_MENU_UNAVAILABLE",
        "저장할 수 없는 메뉴를 빼고 다시 저장해 주세요.",
        no_store=True,
        fields=[
            {"loc": ["body", "menu_ids", index], "type": "favorite_menu_unavailable"}
            for index, menu_id in enumerate(menu_ids)
            if menu_id in unavailable
        ],
    )


@cache
def _catalog_names() -> dict[str, str]:
    # Names only, including saved menus later hidden or excluded. This does not expose
    # recipe details or make those menus eligible for recommendations.
    latest = {}
    for menu in load_catalog(include_imported=True).combos:
        key = menu["combo_id"]
        if key not in latest or menu["version"] > latest[key]["version"]:
            latest[key] = menu
    return {key: menu["name"] for key, menu in latest.items()}


def _household_not_found() -> JSONResponse:
    return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)


def _parent_required() -> JSONResponse:
    return api_error(403, "FORBIDDEN", "부모만 단골 메뉴를 설정할 수 있습니다.", no_store=True)


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    return None if household_id in user.household_ids else _household_not_found()


def _store_error() -> JSONResponse:
    logger.exception("Favorite menu store unavailable")
    return api_error(
        503, "FAVORITE_MENU_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _bad_data() -> JSONResponse:
    logger.error("Invalid household favorites or catalog data")
    return api_error(
        500, "FAVORITE_MENU_DATA_INVALID", "단골 메뉴를 표시할 수 없습니다.", no_store=True
    )


@router.get(
    "",
    response_model=FavoriteMenus | FavoriteMenusWithNames,
    responses=documented_errors(401, 404, 500, 503),
)
def get_favorite_menus(
    hid: UUID, response: Response, user: User, include_names: bool = False
) -> FavoriteMenus | FavoriteMenusWithNames | JSONResponse:
    household_id = str(hid)
    if error := _access_error(household_id, user):
        return error
    try:
        with open_mysql() as connection:
            version, menu_ids = read_favorite_menus(connection, household_id)
        result = FavoriteMenus(version=version, menu_ids=menu_ids)
        if include_names:
            names = _catalog_names() if menu_ids else {}
            result = FavoriteMenusWithNames(
                version=version,
                menu_ids=menu_ids,
                menu_names={key: names[key] for key in menu_ids if key in names},
            )
    except (MySQLError, OSError):
        return _store_error()
    except (KeyError, TypeError, ValueError):
        return _bad_data()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put(
    "",
    response_model=FavoriteMenus,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def put_favorite_menus(
    hid: UUID, request: FavoriteMenusUpdate, response: Response, user: User
) -> FavoriteMenus | JSONResponse:
    household_id = str(hid)
    if error := _access_error(household_id, user):
        return error
    assert user is not None
    if not user.is_parent_in(household_id):
        return _parent_required()
    try:
        if request.menu_ids and not _reviewed_menu_ids().issuperset(request.menu_ids):
            return _menu_unavailable(request.menu_ids, set(request.menu_ids) - _reviewed_menu_ids())
        with open_mysql() as connection:
            version, menu_ids = replace_favorite_menus(
                connection,
                household_id=household_id,
                user_id=user.user_id,
                expected_version=request.expected_version,
                menu_ids=request.menu_ids,
                hidden_ids=HIDDEN,
            )
        result = FavoriteMenus(version=version, menu_ids=menu_ids)
    except ProfileNotFound:
        return _household_not_found()
    except FavoriteMenuHidden as error:
        return _menu_unavailable(request.menu_ids, set(error.menu_ids))
    except ProfileForbidden:
        return _parent_required()
    except FavoriteMenuVersionConflict:
        return api_error(
            409, "VERSION_CONFLICT", "최신 단골 목록을 다시 조회해 주세요.", no_store=True
        )
    except (MySQLError, OSError):
        return _store_error()
    except (KeyError, TypeError, ValueError):
        return _bad_data()
    response.headers["Cache-Control"] = "no-store"
    return result
