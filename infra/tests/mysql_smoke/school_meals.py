"""Verify graph C meal storage against disposable MySQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.school_meals import SchoolMealSaveConflict, save_school_meals


def main() -> None:
    household, other_household = str(uuid4()), str(uuid4())
    first, replacement, other_job = (str(uuid4()) for _ in range(3))
    source = "neis:TEST:SCHOOL"
    ready = Barrier(2)

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.executemany(
            """
            INSERT INTO agent_job (id, household_id, created_by, graph, created_at, updated_at)
            VALUES (%s, %s, %s, 'school_meal', UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            [
                (job, home, str(uuid4()))
                for job, home in (
                    (first, household),
                    (replacement, household),
                    (other_job, other_household),
                )
            ],
        )

    def meal(menu: str) -> list[dict]:
        return [
            {
                "source_id": source,
                "date": "2026-12-01",
                "meal": "lunch",
                "confirmed": True,
                "items": [{"menu": menu, "allergy_numbers": None}],
            }
        ]

    def concurrent_save(_attempt: int) -> None:
        ready.wait(timeout=15)
        save_school_meals(source, meal("현미밥"), first)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(concurrent_save, range(2)))

    save_school_meals(source, meal("보리밥"), replacement)
    save_school_meals(source, meal("현미밥"), first)
    save_school_meals(source, meal("잡곡밥"), other_job)

    try:
        save_school_meals(source, meal("다른 메뉴"), first)
    except SchoolMealSaveConflict:
        pass
    else:
        raise AssertionError("An already saved job accepted a different payload")

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT household_id, items, confirming_job_id FROM school_meal
            WHERE source_id = %s AND household_id IN (%s, %s)
            """,
            (source, household, other_household),
        )
        saved = {
            home: (json.loads(items), job) for home, items, job in cursor.fetchall()
        }
        assert saved == {
            household: ([{"menu": "보리밥", "allergy_numbers": None}], replacement),
            other_household: ([{"menu": "잡곡밥", "allergy_numbers": None}], other_job),
        }
        cursor.execute(
            "SELECT COUNT(*) FROM school_meal_save WHERE job_id IN (%s, %s, %s)",
            (first, replacement, other_job),
        )
        assert cursor.fetchone() == (3,)

    print(
        "MySQL school meals: concurrent replay, replacement, household isolation and null verified."
    )


if __name__ == "__main__":
    main()
