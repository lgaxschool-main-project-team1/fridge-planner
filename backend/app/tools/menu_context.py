"""Assemble the stored menu context consumed by graph A."""

from collections import Counter
from contextlib import closing
from datetime import date, timedelta
from typing import Any

from app.db.connection import open_mysql
from app.db.dinner_plans import read_recent_confirmed_menu_ids
from app.db.households.challenge import read_challenge
from app.db.households.consents import require_service_consent
from app.db.households.favorite_menus import read_favorite_menus
from app.db.households.meal_source import read_child_meal_source_ids
from app.db.households.menu_confirmations import read_confirmed_menus
from app.db.households.profiles import read_profile_menu_snapshot, read_recommendation_child_ids
from app.db.meal_records import read_meal_records
from app.db.school_meal_reader import read_confirmed_school_meals
from app.planning.meal_records import weekly_balance
from app.planning.school_meal import build_school_meal


def build_menu_context(
    household_id: str,
    meal_date: str,
    *,
    child_id: str | None = None,
    school_source_id: str | None = None,
    dinners: list[dict[str, Any]] | None = None,
    favorite_menu_ids: list[str] | None = None,
    recent_menu_ids: list[str] | None = None,
    yesterday_menu_ids: list[str] | None = None,
    conditions: dict[str, Any],
    include_challenge: bool = False,
) -> dict[str, Any]:
    """Build graph A context from trusted household data and meal records.

    Each child has its own school-meal source. ``school_sources`` lists every
    child in profile order with today's confirmed lunch rows of that child's
    source, so graph A can avoid overlapping any of them. A child without a source
    stays in the list with ``source_id: None`` and no rows: graph A then treats the
    household lunch as partly unknown instead of "every child confirmed no meal".
    The weekly food-group counts stay with ``child_id`` (the first child by
    default) and that child's source. Passing ``school_source_id`` uses only it.
    """
    day = date.fromisoformat(meal_date)
    yesterday = day - timedelta(days=1)
    week_start = day - timedelta(days=7)

    with open_mysql() as connection:
        # Hold the household row until the profile and history reads finish.
        connection.begin()
        with closing(connection.cursor()) as cursor:
            require_service_consent(cursor, household_id, lock=True)
        profile_version, allergy_conditions = read_profile_menu_snapshot(
            connection, household_id=household_id
        )
        confirmed_menus = read_confirmed_menus(connection, household_id)
        child_ids = []
        if (
            child_id is None
            or recent_menu_ids is None
            or yesterday_menu_ids is None
            or school_source_id is None
        ):
            child_ids = read_recommendation_child_ids(connection, household_id=household_id)
        if child_id is None:
            child_id = next(iter(child_ids), None)
        if dinners is None and child_id:
            dinners = read_meal_records(connection, household_id, child_id, week_start, yesterday)
        if recent_menu_ids is None and child_ids:
            recent_menu_ids = read_recent_confirmed_menu_ids(
                connection, household_id, child_ids, week_start, day
            )
        if yesterday_menu_ids is None and child_ids:
            yesterday_menu_ids = read_recent_confirmed_menu_ids(
                connection, household_id, child_ids, yesterday, day
            )
        if favorite_menu_ids is None:
            _, favorite_menu_ids = read_favorite_menus(connection, household_id)
        if school_source_id is None:
            by_child = read_child_meal_source_ids(
                connection, household_id=household_id, child_ids=child_ids
            )
            school_source_id = by_child.get(child_id) if child_id else None
            sources = [(child, by_child.get(child)) for child in child_ids]
        else:
            sources = [(child_id, school_source_id)]
        challenge_context = {}
        if include_challenge:
            with closing(connection.cursor()) as cursor:
                challenge_context["household_challenge"] = read_challenge(cursor, household_id)
        schedules = (
            read_confirmed_school_meals(
                connection,
                household_id=household_id,
                source_id=school_source_id,
                start=week_start,
                end=day,
            )
            if school_source_id
            else []
        )
        today_rows = {
            school_source_id: [row for row in schedules if row["date"] == day.isoformat()]
        }
        for _, source_id in sources:
            if source_id and source_id not in today_rows:
                today_rows[source_id] = read_confirmed_school_meals(
                    connection, household_id=household_id, source_id=source_id, start=day, end=day
                )

        connection.commit()

    current_conditions = {
        **conditions,
        **allergy_conditions,
        "confirmed_menus": confirmed_menus,
        "profile_version": profile_version,
    }
    today = [row for row in schedules if row["date"] == day.isoformat()]
    historical_lunches = (
        [
            build_school_meal(
                [row],
                source_id=school_source_id,
                meal_date=date.fromisoformat(row["date"]),
                allergies=allergy_conditions["allergies"],
            )
            for row in schedules
            if row["date"] < day.isoformat()
        ]
        if school_source_id
        else []
    )
    balance = weekly_balance(
        week_start,
        historical_lunches,
        dinners or [],
        household_id=household_id,
        child_id=child_id or "",
        school_source_id=school_source_id,
    )
    counts = Counter(balance["school_lunch"]["food_groups"])
    counts.update(balance["dinner"]["food_groups"])

    return {
        **challenge_context,
        "conditions": current_conditions,
        "favorite_menu_ids": list(favorite_menu_ids),
        "recent_menu_ids": list(recent_menu_ids or []),
        "yesterday_menu_ids": list(dict.fromkeys(yesterday_menu_ids or [])),
        "food_group_counts": dict(counts),
        "school_source_id": school_source_id,
        "school_schedules": today,
        "school_sources": [
            {
                "child_id": child,
                "source_id": source_id,
                "schedules": today_rows[source_id] if source_id else [],
            }
            for child, source_id in sources
        ],
    }
