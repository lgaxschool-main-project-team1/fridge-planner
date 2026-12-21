"""Child-specific plate calendar and weekly food-group balance."""

import logging
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pymysql.err import MySQLError

from app.api.auth import AuthenticatedUser, get_authenticated_user
from app.api.errors import api_error, documented_errors
from app.db.connection import open_mysql
from app.db.households.meal_source import read_child_meal_source
from app.db.meal_records import (
    MealRecordChildNotFound,
    read_calendar_records,
    read_meal_records,
    read_pending_meal_days,
    require_meal_record_child,
)
from app.db.school_meal_reader import read_confirmed_school_meals
from app.planning.meal_records import weekly_balance
from app.planning.school_meal import build_school_meal

router = APIRouter()
logger = logging.getLogger(__name__)
_KST = timezone(timedelta(hours=9))
_WEEK = timedelta(days=7)
_ERRORS = documented_errors(401, 404, 500, 503)
_User = Annotated[AuthenticatedUser | None, Depends(get_authenticated_user)]


class _ChildQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    child_id: UUID


class PlateCalendarQuery(_ChildQuery):
    month: Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]

    @model_validator(mode="after")
    def validate_month(self):
        date.fromisoformat(f"{self.month}-01")
        return self


class WeeklyBalanceQuery(_ChildQuery):
    week_start: Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]

    @model_validator(mode="after")
    def validate_week_start(self):
        if date.fromisoformat(self.week_start) > date.max - _WEEK:
            raise ValueError("The seven-day range exceeds the supported dates")
        return self


class PlateCalendarDay(BaseModel):
    date: date
    status: Literal["tasted", "not_tasted", "taste_unknown", "pending", "unrecorded"]
    meal_status: Literal["confirmed", "not_eaten", "unconfirmed"] | None
    vegetable: str | None
    image_id: UUID | None


class PlateCalendar(BaseModel):
    child_id: UUID
    month: str
    days: list[PlateCalendarDay]


class SchoolLunchBalance(BaseModel):
    confirmed_meals: int
    fully_mapped_meals: int
    food_groups: dict[str, int]
    unclassified_items: int
    estimated_items: int


class DinnerBalance(BaseModel):
    confirmed_meals: int
    unconfirmed_meals: int
    not_eaten_meals: int
    unrecorded_days: int
    meals_with_food_groups: int
    food_groups: dict[str, int]


class WeeklyBalance(BaseModel):
    child_id: UUID
    start_date: date
    end_date: date
    as_of: date | None
    basis: Literal["기록된 끼니 기준"] = "기록된 끼니 기준"
    recorded_meals: int
    message: str
    school_lunch: SchoolLunchBalance
    dinner: DinnerBalance


def _access_error(household_id: str, user: AuthenticatedUser | None) -> JSONResponse | None:
    if user is None:
        return api_error(401, "UNAUTHENTICATED", "로그인이 필요합니다.", no_store=True)
    if household_id not in user.household_ids:
        return api_error(404, "HOUSEHOLD_NOT_FOUND", "가구를 찾을 수 없습니다.", no_store=True)
    return None


def _child_not_found() -> JSONResponse:
    return api_error(404, "CHILD_NOT_FOUND", "가구에서 아이를 찾을 수 없습니다.", no_store=True)


def _store_unavailable() -> JSONResponse:
    logger.exception("Meal record store unavailable")
    return api_error(
        503, "MEAL_RECORD_STORE_UNAVAILABLE", "잠시 후 다시 시도해 주세요.", no_store=True
    )


def _invalid_data() -> JSONResponse:
    logger.error("Invalid stored meal record data")
    return api_error(
        500, "MEAL_RECORD_DATA_INVALID", "식후 기록을 표시할 수 없습니다.", no_store=True
    )


def _calendar_day(
    day: date, saved: tuple[dict, str | None], pending_days: set[date]
) -> PlateCalendarDay:
    record, image_id = saved
    meal_status = record.get("status")
    tasted = record.get("tasted_knowingly")
    if meal_status == "confirmed" and tasted is True:
        status = "tasted"
    elif meal_status == "confirmed" and tasted is False:
        status = "not_tasted"
    elif day in pending_days:
        status = "pending"
    elif meal_status == "confirmed":
        status = "taste_unknown"
    else:
        status = "unrecorded"
    return PlateCalendarDay(
        date=day,
        status=status,
        meal_status=meal_status,
        vegetable=record.get("vegetable"),
        image_id=image_id if meal_status == "confirmed" else None,
    )


@router.get("/v1/households/{hid}/plate-calendar", response_model=PlateCalendar, responses=_ERRORS)
def get_plate_calendar(
    hid: UUID, response: Response, user: _User, query: Annotated[PlateCalendarQuery, Query()]
) -> PlateCalendar | JSONResponse:
    household_id, child_id = str(hid), str(query.child_id)
    if error := _access_error(household_id, user):
        return error
    first = date.fromisoformat(f"{query.month}-01")
    days = monthrange(first.year, first.month)[1]
    last = first.replace(day=days)
    try:
        with open_mysql() as connection:
            # Keep the record and active-job reads on the same snapshot during completion.
            connection.begin()
            require_meal_record_child(connection, household_id, child_id)
            records = read_calendar_records(connection, household_id, child_id, first, last)
            pending = read_pending_meal_days(connection, household_id, child_id, first, last)
        result = PlateCalendar(
            child_id=query.child_id,
            month=query.month,
            days=[
                _calendar_day(day, records.get(day, ({}, None)), pending)
                for day in (first.replace(day=index) for index in range(1, days + 1))
            ],
        )
    except MealRecordChildNotFound:
        return _child_not_found()
    except (MySQLError, OSError):
        return _store_unavailable()
    except (KeyError, TypeError, ValueError):
        return _invalid_data()
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/v1/households/{hid}/weekly-balance", response_model=WeeklyBalance, responses=_ERRORS)
def get_weekly_balance(
    hid: UUID, response: Response, user: _User, query: Annotated[WeeklyBalanceQuery, Query()]
) -> WeeklyBalance | JSONResponse:
    household_id, child_id = str(hid), str(query.child_id)
    if error := _access_error(household_id, user):
        return error
    first = date.fromisoformat(query.week_start)
    last = first + timedelta(days=6)
    through = min(last, datetime.now(_KST).date())
    try:
        lunches, dinners, source_id = [], [], None
        with open_mysql() as connection:
            connection.begin()
            require_meal_record_child(connection, household_id, child_id)
            if first <= through:
                dinners = read_meal_records(connection, household_id, child_id, first, through)
                # The child's own institution (siblings may have different lunches).
                _, source = read_child_meal_source(
                    connection, household_id=household_id, child_id=child_id
                )
                if source is not None:
                    source_id = source.source_id
                    lunches = [
                        build_school_meal(
                            [row], source_id=source_id, meal_date=date.fromisoformat(row["date"])
                        )
                        for row in read_confirmed_school_meals(
                            connection,
                            household_id=household_id,
                            source_id=source_id,
                            start=first,
                            end=through,
                            meal="lunch",
                        )
                    ]
        balance = weekly_balance(
            first,
            lunches,
            dinners,
            household_id=household_id,
            child_id=child_id,
            school_source_id=source_id,
        )
        lunch = balance["school_lunch"]
        dinner = balance["dinner"]
        dinner["unrecorded_days"] -= min(7, (last - through).days)
        school_count, dinner_count = lunch["confirmed_meals"], dinner["confirmed_meals"]
        highlights = []
        for label, groups in (
            ("급식 점심", lunch["food_groups"]),
            ("확인된 저녁", dinner["food_groups"]),
        ):
            if groups:
                # Every group, most first: a tie (단백질 1·채소 1) must not hide one.
                ranked = sorted(groups, key=lambda g: -groups[g])
                counts = "·".join(f"{group} {groups[group]}끼" for group in ranked)
                highlights.append(f"{label}의 {counts}")
        if highlights:
            message = f"기록된 끼니 기준으로 {', '.join(highlights)}를 확인했어요."
        else:
            message = "아직 식품군을 확인할 수 있는 끼니가 없어요."
        result = WeeklyBalance(
            child_id=query.child_id,
            start_date=first,
            end_date=last,
            as_of=through if first <= through else None,
            recorded_meals=school_count + dinner_count,
            message=message,
            school_lunch=lunch,
            dinner=dinner,
        )
    except MealRecordChildNotFound:
        return _child_not_found()
    except (MySQLError, OSError):
        return _store_unavailable()
    except (KeyError, TypeError, ValueError):
        return _invalid_data()
    response.headers["Cache-Control"] = "no-store"
    return result
