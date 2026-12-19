"""Confirmed dinner and taste records, plus calendar-bounded summaries."""

import json
from collections import Counter, defaultdict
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
    revision: int = 1,
) -> dict[str, Any]:
    """Each child can have one dinner record per day, even after a plan changes.

    The record key leaves out ``plan_id`` on purpose: a new plan for the same
    evening is a correction of that day's record, not a second dinner. Store one
    row per key and raise ``revision`` on every correction (docs/contracts/planning_tools.md).
    """
    if type(revision) is not int or revision < 1:
        raise ValueError("revision must be a positive integer")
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
        "revision": revision,
        "status": {True: "confirmed", False: "not_eaten", None: "unconfirmed"}[ate],
        "vegetable": vegetable,
        "tasted_knowingly": tasted_knowingly,
        "food_groups": sorted(set(groups)) if ate is True else [],
    }


def _revision(record) -> int:
    return record.get("revision", 1)


def _normalized(record):
    # Rows written before ``revision`` existed are revision 1.
    return {**record, "revision": _revision(record)}


def _same_lunch_other_cache(a, b) -> bool:
    a, b = _normalized(a), _normalized(b)
    return {a["status"], b["status"]} == {"ok", "cached"} and {**a, "status": b["status"]} == b


def _by_day(records, start, end):
    """One row per day, never an exception for duplicates.

    - An identical replay counts once.
    - A higher ``revision`` is a correction and replaces earlier rows, in any order.
    - A fresh (ok) and a cached copy of the same lunch keep the fresh one.
    - Rows that still differ at the highest revision are a conflict: that day is
      left out of the summary and reported, so one bad day cannot fail the period.
    """
    rows_by_day = defaultdict(list)
    for record in records:
        day = date.fromisoformat(record["date"])
        if start <= day < end:
            rows_by_day[day].append(record)
    result, conflicts = {}, []
    for day, rows in sorted(rows_by_day.items()):
        top = max(_revision(row) for row in rows)
        latest = [row for row in rows if _revision(row) == top]
        chosen = latest[0]
        for row in latest[1:]:
            if _normalized(row) == _normalized(chosen):
                continue
            if _same_lunch_other_cache(chosen, row):
                chosen = row if row["status"] == "ok" else chosen
                continue
            conflicts.append(day)
            break
        else:
            result[day] = chosen
    return result, conflicts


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
    lunch_rows, lunch_conflicts = _by_day(lunches, start, end)
    dinner_rows, dinner_conflicts = _by_day(child_dinners, start, end)
    return lunch_rows, dinner_rows, {"school_lunch": lunch_conflicts, "dinner": dinner_conflicts}


def _summarize(start, end, lunches, dinners, conflicts):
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
            # Menus counted as nothing (no known group: "미계산", not zero) and
            # menus whose groups are R3 name-rule drafts ("추정" on screen).
            "unclassified_items": sum(
                not item.get("food_groups") for row in selected_lunches for item in row["items"]
            ),
            "estimated_items": sum(
                item.get("food_group_source") == "rule"
                for row in selected_lunches
                for item in row["items"]
            ),
        },
        "dinner": {
            "confirmed_meals": len(confirmed_dinners),
            "unconfirmed_meals": sum(row["status"] == "unconfirmed" for row in selected_dinners),
            "not_eaten_meals": sum(row["status"] == "not_eaten" for row in selected_dinners),
            "unrecorded_days": (end - start).days
            - len(selected_dinners)
            - sum(start <= day < end for day in conflicts["dinner"]),
            "meals_with_food_groups": sum(bool(groups) for groups in dinner_groups),
            "food_groups": dict(
                sorted(Counter(group for groups in dinner_groups for group in groups).items())
            ),
        },
        "tastes": dict(sorted(tastes.items())),
        "taste_total": sum(tastes.values()),
        # Days left out because their rows disagree at the same revision.
        "conflicts": {
            kind: [day.isoformat() for day in days if start <= day < end]
            for kind, days in conflicts.items()
        },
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
    lunches, meals, conflicts = _scoped(
        week_start,
        end,
        school_meals,
        dinners,
        household_id=household_id,
        child_id=child_id,
        school_source_id=school_source_id,
    )
    balance = _summarize(week_start, end, lunches, meals, conflicts)
    calendar = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        row = meals.get(day, {})
        status = "conflict" if day in conflicts["dinner"] else row.get("status", "unrecorded")
        calendar.append(
            {
                "date": day.isoformat(),
                "meal_status": status,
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
    as_of: date | None = None,
) -> dict[str, Any]:
    """Summarize a calendar month and the Monday–Sunday segments within it.

    ``as_of`` is today for a month still in progress: days after it are not
    counted as unrecorded, and ``end_date`` says which day the report covers.
    ``complete`` is ``True`` only when the whole month was counted.
    """
    start = month_start.replace(day=1)
    month_end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    end = month_end if as_of is None else max(start, min(month_end, as_of + timedelta(days=1)))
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
        "end_date": (end - timedelta(days=1)).isoformat() if end > start else None,
        "complete": end == month_end,
        "summary": _summarize(start, end, *scoped),
        "weeks": weeks,
    }


# A (menu, vegetable) rate is shared only when this many households answered, so no
# single family's record can be read back from it. Untested hypothesis (확인 필요).
CHALLENGE_SUCCESS_MIN_HOUSEHOLDS = 5


def challenge_success_rates(
    records: Iterable[Mapping[str, Any]], *, min_households: int = CHALLENGE_SUCCESS_MIN_HOUSEHOLDS
) -> list[dict[str, Any]]:
    """Every household's challenge-vegetable taste answers per menu and vegetable.

    ``records`` are current dinner records of all households with the approved
    plan's ``menu_id`` (R6 join). Only a true/false ``tasted_knowingly`` counts
    (기록된 끼니 기준); unknown and not-eaten dinners are left out, and so is a row
    without a valid household, menu or vegetable. ``rate`` is the mean of each
    household's own share, so a family that answers often counts once. Pairs answered
    by fewer than ``min_households`` households are not returned.
    """
    answers: dict[tuple[str, str], dict[str, list[bool]]] = defaultdict(lambda: defaultdict(list))
    for row in records:
        tasted = row.get("tasted_knowingly")
        household, menu_id, vegetable = (
            row.get(key) for key in ("household_id", "menu_id", "vegetable")
        )
        if row.get("status") != "confirmed" or type(tasted) is not bool:
            continue
        if not all(isinstance(v, str) and v.strip() for v in (household, menu_id, vegetable)):
            continue
        answers[menu_id, vegetable][household].append(tasted)
    return [
        {
            "menu_id": menu_id,
            "vegetable": vegetable,
            "households": len(homes),
            "recorded": sum(map(len, homes.values())),
            "tasted": sum(map(sum, homes.values())),
            "rate": round(sum(sum(v) / len(v) for v in homes.values()) / len(homes), 4),
        }
        for (menu_id, vegetable), homes in sorted(answers.items())
        if len(homes) >= min_households
    ]
