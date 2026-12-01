"""Verify that NEIS fallback only reads matching confirmed lunches."""

import json
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

from app.db.connection import open_mysql
from app.tools import school_meal_fallback as fallback


def main() -> None:
    household, other_household, job_id = (str(uuid4()) for _ in range(3))
    source = "neis:B10:1234567"
    other_source = "neis:B10:7654321"
    day = "2026-12-01"
    next_day = "2026-12-02"
    items = [{"menu": "현미밥", "allergy_numbers": None}]

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.executemany(
            """
            INSERT INTO school_meal (
                household_id, source_id, meal_date, meal, items,
                confirmed_empty, confirming_job_id, confirmed_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6))
            """,
            [
                (household, source, day, "lunch", json.dumps(items), False, job_id),
                (household, source, next_day, "lunch", "[]", True, job_id),
                (other_household, source, day, "lunch", "[]", True, job_id),
                (household, other_source, day, "lunch", "[]", True, job_id),
                (household, source, day, "am_snack", "[]", True, job_id),
                (household, source, "2026-12-03", "lunch", "[]", True, job_id),
            ],
        )

    unavailable = {"status": "unavailable", "rows": []}
    with patch.object(fallback, "fetch_neis_meals", return_value=unavailable):
        result = fallback.fetch_neis_meals_with_fallback(
            source, day, next_day, household_id=household
        )
        assert result == {
            "status": "cached",
            "rows": [
                {
                    "source_id": source,
                    "date": day,
                    "meal": "lunch",
                    "confirmed": True,
                    "confirmed_empty": False,
                    "items": items,
                },
                {
                    "source_id": source,
                    "date": next_day,
                    "meal": "lunch",
                    "confirmed": True,
                    "confirmed_empty": True,
                    "items": [],
                },
            ],
        }
        assert (
            fallback.fetch_neis_meals_with_fallback(
                source, day, next_day, household_id=str(uuid4())
            )
            == unavailable
        )

    print(
        "MySQL school meal fallback: household, school, date and lunch scope verified."
    )


if __name__ == "__main__":
    main()
