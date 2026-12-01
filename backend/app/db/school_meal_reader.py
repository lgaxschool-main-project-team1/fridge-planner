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
    meal: str = "lunch",
) -> list[dict[str, Any]]:
    """Return confirmed meals within an inclusive date range."""
    if start > end:
        raise ValueError("start must be no later than end")

    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT meal_date, items, confirmed_empty
            FROM school_meal
            WHERE household_id = %s AND source_id = %s
                AND meal = %s AND meal_date BETWEEN %s AND %s
            ORDER BY meal_date
            """,
            (household_id, source_id, meal, start, end),
        )
        return [
            {
                "source_id": source_id,
                "date": meal_date.isoformat(),
                "meal": meal,
                "confirmed": True,
                "confirmed_empty": bool(confirmed_empty),
                "items": json.loads(items),
            }
            for meal_date, items, confirmed_empty in cursor.fetchall()
        ]
