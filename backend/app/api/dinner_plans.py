"""List and read approved plans without exposing their stored graph state."""

import logging
from datetime import UTC, date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, ValidationError, computed_field, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.dinner_plans import InvalidDinnerPlanData, list_dinner_plans, read_dinner_plan
from app.db.meal_records import MealRecordChildNotFound
from app.jobs.creation import IdempotencyConflict
from app.jobs.meal_checks import (
    MealCheckConflict,
    MealCheckForbidden,
    MealCheckNotFound,
    open_meal_check,
)
from app.planning.measures import challenge_reading, household_reading
from app.planning.oven_menus import plan_uses_oven

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1/households/{hid}/dinner-plans", tags=["dinner plans"])


class PlanResponseModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Menu(PlanResponseModel):
    name: str
    menu_id: str | None = None
    version: int | None = None


class Product(PlanResponseModel):
    product_id: str
    name: str
    source: str


class Ingredient(PlanResponseModel):
    ingredient_id: str
    name: str
    unit: str
    need_min: float | None
    need_max: float | None
    presence: bool | None = None
    to_buy: bool
    _challenge_amount: str | None = None

    @computed_field
    @property
    def display_amount(self) -> str | None:
        """The same kitchen wording as the recipe screen; None shows the amount as is."""
        return self._challenge_amount or household_reading(
            self.name, self.unit, self.need_min, self.need_max
        )


class IngredientCheck(PlanResponseModel):
    ingredient_id: str
    name: str | None = None
    present: bool | None = None
    without: bool | None = None


class Portion(PlanResponseModel):
    adult: int
    child: int


class MealRecordJob(PlanResponseModel):
    child_id: UUID
    job_id: UUID


class DinnerPlanItem(PlanResponseModel):
    plan_id: UUID
    meal_date: date
    version: int
    status: Literal["approved", "substitute"]
    menu: Menu
    approved_at: datetime


class DinnerPlanPage(PlanResponseModel):
    items: list[DinnerPlanItem]
    next_cursor: str | None


class SideDish(Menu):
    place: Literal["soup", "vegetable", "kimchi"]
    child_tip: str | None = None


class ChallengeGuide(PlanResponseModel):
    """How to shape, prepare and serve today's challenge vegetable (#375)."""

    form: str | None = None
    prep: str | None = None
    serve: str | None = None


class DinnerPlanDetail(DinnerPlanItem):
    side_dishes: list[SideDish] | None = None
    stock_recipe_use_supported: bool = True
    oven_preheat_supported: bool = False
    approved_by: str
    child_tip: str | None = None
    challenge_vegetable: str | None = None
    challenge_guide: ChallengeGuide | None = None
    food_groups: list[str]
    basis_servings: Portion | None = None
    ingredients: list[Ingredient] | None = None
    ingredient_checks: list[IngredientCheck] | None = None
    to_buy: list[str] | None = None
    product: Product | None = None
    meal_record_jobs: list[MealRecordJob]

    @model_validator(mode="after")
    def set_challenge_amount(self) -> Self:
        if self.challenge_guide and self.basis_servings:
            for ingredient in self.ingredients or []:
                if ingredient.name == self.challenge_vegetable:
                    ingredient._challenge_amount = challenge_reading(
                        self.challenge_guide.form,
                        self.basis_servings.child,
                        ingredient.need_min,
                        ingredient.need_max,
                    )
        return self


ActiveUser = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]


def _access_error(user: AuthenticatedUser | None, hid: UUID) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if str(hid) not in user.household_ids:
        return _not_found()
    return None


def _not_found() -> JSONResponse:
    return api_error(404, "DINNER_PLAN_NOT_FOUND", "저녁 계획을 찾을 수 없습니다.", no_store=True)


def _store_error(error: Exception) -> JSONResponse:
    logger.error("dinner plan store unavailable exception_type=%s", type(error).__name__)
    return api_error(
        503, "DINNER_PLAN_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _data_error(error: Exception) -> JSONResponse:
    logger.error("invalid stored dinner plan exception_type=%s", type(error).__name__)
    return api_error(
        500, "DINNER_PLAN_DATA_INVALID", "저녁 계획을 표시할 수 없습니다.", no_store=True
    )


def _decode_cursor(value: str) -> tuple[date, str]:
    day, _, plan_id = value.partition(":")
    parsed_day = date.fromisoformat(day)
    parsed_id = UUID(plan_id)
    if value != f"{parsed_day.isoformat()}:{parsed_id}":
        raise ValueError("Invalid dinner plan cursor")
    return parsed_day, str(parsed_id)


@router.get("", response_model=DinnerPlanPage, responses=documented_errors(401, 404, 500, 503))
def get_dinner_plans(
    hid: UUID,
    response: Response,
    user: ActiveUser,
    start_date: date | None = None,
    end_date: date | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=47)] = None,
) -> DinnerPlanPage | JSONResponse:
    if error := _access_error(user, hid):
        return error
    if start_date is not None and end_date is not None and start_date > end_date:
        return api_error(
            422, "INVALID_DATE_RANGE", "조회 날짜 범위를 확인해 주세요.", no_store=True
        )
    try:
        before = _decode_cursor(cursor) if cursor is not None else None
    except ValueError:
        return api_error(422, "INVALID_CURSOR", "조회 위치를 확인해 주세요.", no_store=True)

    try:
        with open_mysql() as connection:
            rows = list_dinner_plans(
                connection,
                str(hid),
                start_date=start_date,
                end_date=end_date,
                before=before,
                limit=limit + 1,
            )
        items = [DinnerPlanItem.model_validate(row) for row in rows[:limit]]
    except (InvalidDinnerPlanData, ValidationError) as error:
        return _data_error(error)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        return _store_error(error)
    last = items[-1] if len(rows) > limit else None
    response.headers["Cache-Control"] = "no-store"
    return DinnerPlanPage(
        items=items, next_cursor=f"{last.meal_date}:{last.plan_id}" if last else None
    )


@router.get(
    "/{plan_id}", response_model=DinnerPlanDetail, responses=documented_errors(401, 404, 500, 503)
)
def get_dinner_plan(
    hid: UUID,
    plan_id: UUID,
    response: Response,
    user: ActiveUser,
) -> DinnerPlanDetail | JSONResponse:
    if error := _access_error(user, hid):
        return error
    try:
        with open_mysql() as connection:
            row = read_dinner_plan(connection, str(hid), str(plan_id))
        if row is None:
            return _not_found()
        detail = DinnerPlanDetail.model_validate(
            {**row, "oven_preheat_supported": plan_uses_oven(row)}
        )
    except (InvalidDinnerPlanData, ValidationError) as error:
        return _data_error(error)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        return _store_error(error)
    response.headers["Cache-Control"] = "no-store"
    return detail


class MealCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    child_id: UUID


class MealCheckAccepted(BaseModel):
    job_id: UUID
    status: Literal["needs_input"] = "needs_input"


@router.post(
    "/{plan_id}/meal-check",
    status_code=202,
    response_model=MealCheckAccepted,
    responses=documented_errors(401, 403, 404, 409, 500, 503),
)
def start_meal_check(
    hid: UUID,
    plan_id: UUID,
    request: MealCheckRequest,
    response: Response,
    user: ActiveUser,
    idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
) -> MealCheckAccepted | JSONResponse:
    if error := _access_error(user, hid):
        return error
    if not user.is_parent_in(str(hid)):
        return _meal_check_forbidden()
    try:
        with open_mysql() as connection:
            job_id = open_meal_check(
                connection,
                household_id=str(hid),
                actor_id=user.user_id,
                plan_id=str(plan_id),
                child_id=str(request.child_id),
                idempotency_key=idempotency_key,
                now=datetime.now(UTC),
            )
        accepted = MealCheckAccepted(job_id=job_id)
    except (MealCheckNotFound, MealRecordChildNotFound):
        return _not_found()
    except MealCheckForbidden:
        return _meal_check_forbidden()
    except MealCheckConflict:
        return api_error(
            409,
            "MEAL_CHECK_CONFLICT",
            "현재 식후 기록과 작업 상태를 다시 확인해 주세요.",
            no_store=True,
        )
    except IdempotencyConflict:
        return api_error(
            409,
            "IDEMPOTENCY_CONFLICT",
            "같은 요청 키에 다른 아이를 지정할 수 없습니다.",
            no_store=True,
        )
    except (InvalidDinnerPlanData, ValidationError) as error:
        return _data_error(error)
    except (MySQLError, OSError, KeyError, ValueError) as error:
        return _store_error(error)
    response.headers["Cache-Control"] = "no-store"
    return accepted


def _meal_check_forbidden() -> JSONResponse:
    return api_error(403, "FORBIDDEN", "보호자만 식후 기록을 정정할 수 있습니다.", no_store=True)
