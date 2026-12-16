"""Read reviewed menus and store a parent's family confirmation."""

import logging
from functools import cache
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.favorite_menus import read_favorite_menus
from app.db.households.menu_confirmations import (
    MenuConfirmationVersionConflict,
    menu_confirmation_state,
    read_menu_confirmations,
    save_menu_confirmation,
)
from app.db.households.profiles import ProfileForbidden, ProfileNotFound, read_profile_menu_snapshot
from app.jobs.creation import IdempotencyConflict
from app.planning.catalog import load_catalog
from app.planning.menu_tools import R3MenuTools

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}/menus", tags=["menus"])

FoodGroup = Literal["곡류", "단백질", "채소", "과일", "유제품"]
MenuListStatus = Literal[
    "ok",
    "no_menu",
    "excluded",
    "not_found",
    "allergy_status_missing",
    "allergy_unresolved",
    "conditions_invalid",
]
ChildSplit = Literal["together", "split", "pending"]
MenuRole = Literal["one_dish", "main", "soup", "side", "kimchi", "unknown"]
Cuisine = Literal["한식", "양식", "중식", "일식", "동남아", "퓨전", "기타"]
Course = Literal["main", "side"]
CookMethod = Literal["국·탕", "찌개·전골", "볶음", "조림", "구이·전", "무침·나물", "찜", "기타"]
MainIngredient = Literal["고기", "해산물", "달걀·두부", "채소", "기타"]
ConfirmationCode = Literal["allergy_unknown", "allergy_status_unknown", "label_unconfirmed"]
MenuID = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]
Version = Annotated[int, Field(strict=True, ge=0, le=2**63 - 1)]
MenuVersion = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
IngredientID = Annotated[str, StringConstraints(min_length=1, max_length=128)]
_ERRORS = documented_errors(401, 403, 404, 500, 503)


class MenuListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    food_group: FoodGroup | None = None
    favorite_only: bool = False
    sort: Literal["favorites_first", "name"] = "favorites_first"
    child_split: ChildSplit | None = None
    role: MenuRole | None = None
    cuisine: Cuisine | None = None
    # #316 메인/사이드 tab and filters; repeat a key for OR.
    course: Course | None = None
    cooking_method: list[CookMethod] = []
    main_ingredient: list[MainIngredient] = []
    keep: bool | None = None
    offset: Annotated[int, Field(ge=0, le=2**31 - 1)] = 0
    limit: Annotated[int, Field(ge=1, le=50)] = 20


class ConfirmationState(BaseModel):
    status: Literal["confirmed", "not_confirmed", "reconfirm_required"]
    version: int
    confirmed_menu_version: int | None


class ReviewedMenu(BaseModel):
    menu_id: str
    version: int
    name: str
    main_food_group: FoodGroup | None
    favorite: bool
    cooking_confirmed: bool
    time_measured: bool
    # #309: together (함께 먹기) | split (매운 양념 전 분리 안내 있음) | pending (분리 판단 대기).
    child_split: ChildSplit
    # #316 facts, null until classified (menu_class.py).
    course: Course | None = None
    role: MenuRole | None = None
    cooking_method: CookMethod | None = None
    main_ingredient: MainIngredient | None = None
    keep: bool | None = None
    cuisine: Cuisine | None = None
    needs_confirmation: list[ConfirmationCode]
    confirmation: ConfirmationState


class ReviewedMenuList(BaseModel):
    status: MenuListStatus
    total: int
    next_offset: int | None
    catalog_scope: Literal["reviewed", "seed_only"]
    items: list[ReviewedMenu]


class IngredientAmount(BaseModel):
    min: float
    max: float


class VegetableForm(BaseModel):
    form: Literal["whole", "cut", "minced", "ground"] | None = None
    position: Literal["separate", "on_top", "mixed", "main"] | None = None
    step: int | None = None
    stock_only: bool = False


class MenuIngredient(BaseModel):
    ingredient_id: str
    name: str
    unit: str
    amount: IngredientAmount | None
    amount_basis: Literal["household_estimate"] | None = None
    # Kitchen wording for a gram amount, e.g. "약 2½작은술 (12g)"; display only.
    display_amount: str | None = None
    pantry: bool
    allergen_ingredients: list[str] | None
    # Label-check rows only: allergens some products contain (look for them on the label).
    check_allergens: list[str] = Field(default_factory=list)
    # #316: {form, position, step} for a vegetable, {stock_only: true} for stock only.
    vegetable_form: VegetableForm | None = None


class ProductCheck(BaseModel):
    ingredient_id: str
    product_id: str | None = None
    label_hash: str | None = None
    requested_codes: list[str] = Field(default_factory=list)
    allowed: list[Literal["declare", "exclude", "unresolved"]]


class RecipeStep(BaseModel):
    no: int
    text: str


class RecipeSplit(BaseModel):
    after_step: int
    instruction: str


class GuideTerm(BaseModel):
    word: str
    text: str


class GuideStep(BaseModel):
    no: int
    title: str | None
    text: str
    cues: list[str]
    terms: list[GuideTerm]


class GuideSteps(BaseModel):
    common: list[GuideStep]
    adult: list[GuideStep]
    child: list[GuideStep]


class GuideSource(BaseModel):
    name: str
    url: str


class RecipeGuide(BaseModel):
    """Beginner guide (recipe_guides.py); the original step text stays in RecipeSteps."""

    tools: list[str]
    before_start: list[str]
    steps: GuideSteps
    tip: str | None
    rewritten: bool
    method: str
    sources: list[GuideSource]


class RecipeSteps(BaseModel):
    common: list[RecipeStep]
    adult: list[RecipeStep]
    child: list[RecipeStep]
    split: RecipeSplit | None
    guide: RecipeGuide | None = None


class ReviewedMenuDetail(ReviewedMenu):
    steps: RecipeSteps
    profile_version: int
    ingredients: list[MenuIngredient]
    product_checks: list[ProductCheck]
    can_confirm: bool


class ProductObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    declared: Annotated[bool, Field(strict=True)]


class ProductAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ingredient_id: IngredientID
    product_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    label_hash: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    observations: list[ProductObservation] = Field(min_length=1, max_length=30)


class MenuConfirmationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    menu_version: MenuVersion
    expected_profile_version: Version
    expected_version: Version
    product_answers: list[ProductAnswer] = Field(max_length=100)


class MenuConfirmationResult(BaseModel):
    menu_id: str
    menu_version: int
    profile_version: int
    confirmation: ConfirmationState


class MenuNotFound(Exception):
    pass


class MenuConfirmationUnresolved(Exception):
    pass


@cache
def _list_tools(*, include_imported: bool) -> R3MenuTools:
    catalog = load_catalog()
    list_catalog = load_catalog(include_imported=True) if include_imported else None
    return R3MenuTools(catalog, list_catalog=list_catalog)


def _household_not_found() -> JSONResponse:
    return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)


def _parent_required() -> JSONResponse:
    return api_error(403, "FORBIDDEN", "부모만 가족 메뉴를 확인할 수 있습니다.", no_store=True)


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return _household_not_found()
    if not user.is_parent_in(household_id):
        return _parent_required()
    return None


def _bad_data() -> JSONResponse:
    logger.error("Invalid profile or catalog data for family menus")
    return api_error(500, "MENU_LIST_DATA_INVALID", "메뉴를 표시할 수 없습니다.", no_store=True)


def _store_error(code: str) -> JSONResponse:
    logger.exception("Family menu store unavailable")
    return api_error(503, code, "잠시 후 다시 시도해 주세요.", no_store=True)


def _no_menu() -> JSONResponse:
    return api_error(404, "MENU_NOT_FOUND", "메뉴를 찾을 수 없습니다.", no_store=True)


def _version_conflict() -> JSONResponse:
    return api_error(
        409, "VERSION_CONFLICT", "최신 메뉴와 가족 조건을 다시 조회해 주세요.", no_store=True
    )


def _can_include_imported(conditions: dict) -> bool:
    # Imported ingredient aliases are not yet safe for ID-based family exclusions (#262).
    return not conditions.get("required_exclusions")


def _current_detail(conditions: dict, menu_id: str, menu_version: int | None) -> dict:
    tools = _list_tools(include_imported=_can_include_imported(conditions))
    detail = tools.reviewed_menu_detail(conditions, menu_id)
    if detail is None:
        raise MenuNotFound
    if menu_version is not None and detail["version"] != menu_version:
        raise MenuConfirmationVersionConflict
    return detail


@router.get("", response_model=ReviewedMenuList, responses=_ERRORS)
def list_reviewed_menus(
    hid: UUID, response: Response, user: User, query: Annotated[MenuListQuery, Query()]
) -> ReviewedMenuList | JSONResponse:
    household_id = str(hid)
    if error := _access_error(household_id, user):
        return error
    try:
        with open_mysql() as connection:
            connection.begin()
            profile_version, conditions = read_profile_menu_snapshot(
                connection, household_id=household_id
            )
            include_imported = _can_include_imported(conditions)
            _, favorite_menu_ids = read_favorite_menus(connection, household_id)
            result = _list_tools(include_imported=include_imported).menu_list(
                conditions,
                query=query.q,
                food_group=query.food_group,
                offset=query.offset,
                limit=query.limit,
                favorite_menu_ids=favorite_menu_ids,
                favorite_only=query.favorite_only,
                sort_by=query.sort,
                child_split=query.child_split,
                role=query.role,
                cuisine=query.cuisine,
                course=query.course,
                cooking_methods=query.cooking_method,
                main_ingredients=query.main_ingredient,
                keep=query.keep,
            )
            stored = read_menu_confirmations(
                connection, household_id, [item["menu_id"] for item in result["items"]]
            )

        for item in result["items"]:
            item["confirmation"] = menu_confirmation_state(
                stored.get(item["menu_id"]),
                item["version"],
                profile_version,
                blocked=bool(item["needs_confirmation"]),
            )
        payload = ReviewedMenuList.model_validate(
            {**result, "catalog_scope": "reviewed" if include_imported else "seed_only"}
        )
    except ProfileNotFound:
        return _household_not_found()
    except (MySQLError, OSError):
        return _store_error("MENU_LIST_STORE_UNAVAILABLE")
    except (KeyError, TypeError, ValueError):
        return _bad_data()
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.get(
    "/{menu_id}",
    response_model=ReviewedMenuDetail,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def get_reviewed_menu(
    hid: UUID,
    menu_id: MenuID,
    response: Response,
    user: User,
    version: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> ReviewedMenuDetail | JSONResponse:
    household_id = str(hid)
    if error := _access_error(household_id, user):
        return error
    try:
        with open_mysql() as connection:
            connection.begin()
            profile_version, conditions = read_profile_menu_snapshot(
                connection, household_id=household_id
            )
            detail = _current_detail(conditions, menu_id, version)
            stored = read_menu_confirmations(connection, household_id, [menu_id]).get(menu_id)
            _, favorite_menu_ids = read_favorite_menus(connection, household_id)

        blocked = bool(detail["needs_confirmation"])
        payload = ReviewedMenuDetail.model_validate(
            {
                **detail,
                "profile_version": profile_version,
                "favorite": menu_id in favorite_menu_ids,
                "confirmation": menu_confirmation_state(
                    stored, detail["version"], profile_version, blocked=blocked
                ),
                "product_checks": [
                    ProductCheck(ingredient_id=ingredient_id, allowed=["exclude", "unresolved"])
                    for ingredient_id in detail["product_check_ids"]
                ],
                "can_confirm": not blocked,
            }
        )
    except ProfileNotFound:
        return _household_not_found()
    except MenuNotFound:
        return _no_menu()
    except MenuConfirmationVersionConflict:
        return _version_conflict()
    except (MySQLError, OSError):
        return _store_error("MENU_CONFIRMATION_STORE_UNAVAILABLE")
    except (KeyError, TypeError, ValueError):
        return _bad_data()
    response.headers["Cache-Control"] = "no-store"
    return payload


@router.put(
    "/{menu_id}/confirmation",
    response_model=MenuConfirmationResult,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def put_menu_confirmation(
    hid: UUID,
    menu_id: MenuID,
    request: MenuConfirmationUpdate,
    response: Response,
    user: User,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> MenuConfirmationResult | JSONResponse:
    household_id = str(hid)
    if error := _access_error(household_id, user):
        return error
    assert user is not None
    try:
        request_key = str(UUID(idempotency_key or ""))
    except ValueError:
        return api_error(
            422, "INVALID_IDEMPOTENCY_KEY", "요청 키는 UUID여야 합니다.", no_store=True
        )

    def validate(conditions: dict) -> None:
        detail = _current_detail(conditions, menu_id, request.menu_version)
        # Until a verified product source is connected, only label-free menus can be saved.
        if detail["needs_confirmation"] or request.product_answers:
            raise MenuConfirmationUnresolved

    try:
        with open_mysql() as connection:
            result = save_menu_confirmation(
                connection,
                household_id=household_id,
                user_id=user.user_id,
                menu_id=menu_id,
                request_key=request_key,
                request=request.model_dump(mode="json"),
                validate=validate,
            )
        payload = MenuConfirmationResult.model_validate(result)
    except ProfileNotFound:
        return _household_not_found()
    except ProfileForbidden:
        return _parent_required()
    except MenuNotFound:
        return _no_menu()
    except MenuConfirmationVersionConflict:
        return _version_conflict()
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 입력을 사용할 수 없습니다.",
            no_store=True,
        )
    except MenuConfirmationUnresolved:
        return api_error(
            422,
            "MENU_CONFIRMATION_UNRESOLVED",
            "가족 조건과 제품 표시를 먼저 확인해 주세요.",
            no_store=True,
        )
    except (MySQLError, OSError):
        return _store_error("MENU_CONFIRMATION_STORE_UNAVAILABLE")
    except (KeyError, TypeError, ValueError):
        return _bad_data()
    response.headers["Cache-Control"] = "no-store"
    return payload
