"""Confirmed dinner and taste records, plus calendar-bounded summaries."""

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any


def build_meal_record(
    *,
    household_id: str,
    child_id: str,
    meal_date: date,
    plan_id: str,
    ate: bool | None,
    vegetable: str | None = None,
    tasted_knowingly: bool | None = None,
    food_groups: Iterable[str] = (),
) -> dict[str, Any]:
    """Each child can have one dinner record per day, even after a plan changes."""
    if type(meal_date) is not date:
        raise ValueError("meal_date must be a calendar date without a time")
    if any(
        not isinstance(value, str) or not value.strip()
        for value in (household_id, child_id, plan_id)
    ):
        raise ValueError("household, child and plan identity are required")
    if any(value is not None and type(value) is not bool for value in (ate, tasted_knowingly)):
        raise ValueError("meal and taste responses must be true, false or null")
    if vegetable is not None and (not isinstance(vegetable, str) or not vegetable.strip()):
        raise ValueError("a challenge vegetable must have a name")
    if tasted_knowingly is not None and (ate is not True or not vegetable):
        raise ValueError(
            "a taste response requires a confirmed meal with a known challenge vegetable"
        )
    if isinstance(food_groups, str):
        raise ValueError("food groups must be an iterable of group names")
    groups = tuple(food_groups)
    if any(not isinstance(group, str) or not group.strip() for group in groups):
        raise ValueError("food group names are required")
    day = meal_date.isoformat()
    return {
        "record_key": json.dumps([household_id, child_id, day, "dinner"], ensure_ascii=False),
        "household_id": household_id,
        "child_id": child_id,
        "date": day,
        "meal": "dinner",
        "plan_id": plan_id,
        "status": {True: "confirmed", False: "not_eaten", None: "unconfirmed"}[ate],
        "vegetable": vegetable,
        "tasted_knowingly": tasted_knowingly,
        "food_groups": sorted(set(groups)) if ate is True else [],
    }


def _by_day(records, start, end):
    result = {}
    for record in records:
        day = date.fromisoformat(record["date"])
        if start <= day < end:
            earlier = result.get(day)
            if earlier is not None and earlier != record:
                if {earlier["status"], record["status"]} != {"ok", "cached"} or {
                    **earlier,
                    "status": record["status"],
                } != record:
                    raise ValueError(f"conflicting meal records for {day.isoformat()}")
                if record["status"] == "cached":
                    continue
            result[day] = record
    return result


def _scoped(start, end, school_meals, dinners, *, household_id, child_id, school_source_id):
    lunches = (
        row
        for row in school_meals
        if school_source_id
        and row.get("source_id") == school_source_id
        and row.get("meal") == "lunch"
        and row.get("status") in ("ok", "cached", "partial", "mapping_failed")
    )
    child_dinners = (
        row
        for row in dinners
        if row.get("household_id") == household_id
        and row.get("child_id") == child_id
        and row.get("meal") == "dinner"
    )
    return _by_day(lunches, start, end), _by_day(child_dinners, start, end)


def _summarize(start, end, lunches, dinners):
    selected_lunches = [row for day, row in lunches.items() if start <= day < end]
    selected_dinners = [row for day, row in dinners.items() if start <= day < end]
    confirmed_dinners = [row for row in selected_dinners if row["status"] == "confirmed"]
    lunch_groups = [
        {group for item in row["items"] for group in (item.get("food_groups") or ())}
        for row in selected_lunches
    ]
    dinner_groups = [set(row["food_groups"]) for row in confirmed_dinners]
    tastes = Counter(
        row["vegetable"] for row in confirmed_dinners if row["tasted_knowingly"] is True
    )
    return {
        "start_date": start.isoformat(),
        "end_date": (end - timedelta(days=1)).isoformat(),
        "school_lunch": {
            "confirmed_meals": len(selected_lunches),
            "fully_mapped_meals": sum(
                row["status"] in ("ok", "cached") for row in selected_lunches
            ),
            "food_groups": dict(
                sorted(Counter(group for groups in lunch_groups for group in groups).items())
            ),
        },
        "dinner": {
            "confirmed_meals": len(confirmed_dinners),
            "unconfirmed_meals": sum(row["status"] == "unconfirmed" for row in selected_dinners),
            "not_eaten_meals": sum(row["status"] == "not_eaten" for row in selected_dinners),
            "unrecorded_days": (end - start).days - len(selected_dinners),
            "meals_with_food_groups": sum(bool(groups) for groups in dinner_groups),
            "food_groups": dict(
                sorted(Counter(group for groups in dinner_groups for group in groups).items())
            ),
        },
        "tastes": dict(sorted(tastes.items())),
        "taste_total": sum(tastes.values()),
    }


def weekly_balance(
    week_start: date,
    school_meals: Iterable[Mapping[str, Any]],
    dinners: Iterable[Mapping[str, Any]],
    *,
    household_id: str,
    child_id: str,
    school_source_id: str | None,
) -> dict[str, Any]:
    """Count observed meal groups over seven days starting on the given date."""
    end = week_start + timedelta(days=7)
    lunches, meals = _scoped(
        week_start,
        end,
        school_meals,
        dinners,
        household_id=household_id,
        child_id=child_id,
        school_source_id=school_source_id,
    )
    balance = _summarize(week_start, end, lunches, meals)
    calendar = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        row = meals.get(day, {})
        calendar.append(
            {
                "date": day.isoformat(),
                "meal_status": row.get("status", "unrecorded"),
                "vegetable": row.get("vegetable"),
                "tasted_knowingly": row.get("tasted_knowingly"),
            }
        )
    return {**balance, "calendar": calendar}


def monthly_report(
    month_start: date,
    school_meals: Iterable[Mapping[str, Any]],
    dinners: Iterable[Mapping[str, Any]],
    *,
    household_id: str,
    child_id: str,
    school_source_id: str | None,
) -> dict[str, Any]:
    """Summarize a calendar month and the Monday–Sunday segments within it."""
    start = month_start.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    scoped = _scoped(
        start,
        end,
        school_meals,
        dinners,
        household_id=household_id,
        child_id=child_id,
        school_source_id=school_source_id,
    )
    weeks = []
    week = start
    while week < end:
        next_week = min(week + timedelta(days=7 - week.weekday()), end)
        weeks.append(_summarize(week, next_week, *scoped))
        week = next_week
    return {
        "month": start.isoformat()[:7],
        "summary": _summarize(start, end, *scoped),
        "weeks": weeks,
    }
