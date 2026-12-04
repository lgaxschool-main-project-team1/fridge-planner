"""Read parent-confirmed school meals for one household and source."""

import json
from contextlib import closing
from datetime import date
from typing import Any

from pymysql.connections import Connection


def read_confirmed_school_meals(
    connection: Connection,
    *,
    household_id: str,
    source_id: str,
    start: date,
    end: date,
    meal: str | None = "lunch",
) -> list[dict[str, Any]]:
    """Return confirmed meals within an inclusive date range."""
    if start > end:
        raise ValueError("start must be no later than end")

    params = (household_id, source_id, start, end)
    meal_filter = " AND meal = %s" if meal is not None else ""
    if meal is not None:
        params = (*params, meal)
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"""
            SELECT meal_date, meal, items, confirmed_empty
            FROM school_meal
            WHERE household_id = %s AND source_id = %s
                AND meal_date BETWEEN %s AND %s{meal_filter}
            ORDER BY meal_date, FIELD(meal, 'am_snack', 'lunch', 'pm_snack', 'snack', 'dinner')
            """,
            params,
        )
        return [
            {
                "source_id": source_id,
                "date": meal_date.isoformat(),
                "meal": stored_meal,
                "confirmed": True,
                "confirmed_empty": bool(confirmed_empty),
                "items": json.loads(items),
            }
            for meal_date, stored_meal, items, confirmed_empty in cursor.fetchall()
        ]
