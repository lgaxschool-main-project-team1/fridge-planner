"""Use parent-confirmed lunches when the live NEIS lookup is unavailable."""

from datetime import date
from typing import Any

from app.db.connection import open_mysql
from app.db.school_meal_reader import read_confirmed_school_meals
from app.tools.neis_meals import fetch_neis_meals


def fetch_neis_meals_with_fallback(
    source_id: str, start: str, end: str, *, household_id: str
) -> dict[str, Any]:
    """Fetch NEIS lunches with a fallback scoped to the worker job's household."""
    live = fetch_neis_meals(source_id, start, end)
    if live["status"] != "unavailable":
        return live

    with open_mysql() as connection:
        stored = read_confirmed_school_meals(
            connection,
            household_id=household_id,
            source_id=source_id,
            start=date.fromisoformat(start),
            end=date.fromisoformat(end),
            meal="lunch",
        )

    if stored:
        return {"status": "cached", "rows": stored}
    return live
