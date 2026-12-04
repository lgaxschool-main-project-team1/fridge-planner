"""Verify graph C meal storage against disposable MySQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from threading import Barrier
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.school_meals import SchoolMealSaveConflict, save_school_meals


def main() -> None:
    household, other_household = str(uuid4()), str(uuid4())
    first, replacement, other_job, delayed, same_time, unconfirmed = (
        str(uuid4()) for _ in range(6)
    )
    photo_job = str(uuid4())
    earlier = datetime.fromisoformat("2026-12-01T10:00:00")
    latest = datetime.fromisoformat("2026-12-01T10:05:00")
    source = "neis:TEST:SCHOOL"
    ready = Barrier(2)

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.executemany(
            """
            INSERT INTO agent_job (
                id, household_id, created_by, graph, accepted_at, created_at, updated_at
            )
            VALUES (%s, %s, %s, 'school_meal', %s, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """,
            [
                (job, home, str(uuid4()), accepted)
                for job, home, accepted in (
                    (first, household, earlier),
                    (replacement, household, latest),
                    (other_job, other_household, earlier),
                    (delayed, household, earlier),
                    (same_time, household, latest),
                    (unconfirmed, household, None),
                    (photo_job, household, latest),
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

    def concurrent_save(_attempt: int) -> int:
        ready.wait(timeout=15)
        return save_school_meals(source, meal("현미밥"), first)

    with ThreadPoolExecutor(max_workers=2) as pool:
        counts = list(pool.map(concurrent_save, range(2)))
    assert counts == [1, 1], counts

    assert save_school_meals(source, meal("보리밥"), replacement) == 1
    assert save_school_meals(source, meal("현미밥"), first) == 1
    assert save_school_meals(source, meal("잡곡밥"), other_job) == 1
    assert save_school_meals(source, meal("늦게 저장한 메뉴"), delayed) == 0
    assert save_school_meals(source, meal("확인 시각이 같은 메뉴"), same_time) == 0

    assert save_school_meals(source, meal("늦게 저장한 메뉴"), delayed) == 0

    try:
        save_school_meals(source, meal("미확인 메뉴"), unconfirmed)
    except ValueError as error:
        assert str(error) == "School meal job has no accepted confirmation time"
    else:
        raise AssertionError("A job without confirmation time was saved")

    try:
        save_school_meals(source, meal("다른 메뉴"), first)
    except SchoolMealSaveConflict:
        pass
    else:
        raise AssertionError("An already saved job accepted a different payload")

    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT household_id, items, confirming_job_id, confirmed_at FROM school_meal
            WHERE source_id = %s AND household_id IN (%s, %s)
            """,
            (source, household, other_household),
        )
        saved = {
            home: (json.loads(items), job, accepted)
            for home, items, job, accepted in cursor.fetchall()
        }
        assert saved == {
            household: (
                [{"menu": "보리밥", "allergy_numbers": None}],
                replacement,
                latest,
            ),
            other_household: (
                [{"menu": "잡곡밥", "allergy_numbers": None}],
                other_job,
                earlier,
            ),
        }
        cursor.execute(
            "SELECT COUNT(*) FROM school_meal_save WHERE job_id IN (%s, %s, %s, %s, %s, %s)",
            (first, replacement, other_job, delayed, same_time, unconfirmed),
        )
        assert cursor.fetchone() == (5,)

    print(
        "MySQL school meals: late or equal-time confirmations did not replace newer meals."
    )
    print(
        "MySQL school meals: concurrent replay, replacement, household isolation and null verified."
    )

    photo_source = "photo:TM-02"
    photo_rows = [
        {**meal("시험 메뉴")[0], "source_id": photo_source, "meal": meal_type}
        for meal_type in ("lunch", "dinner", "snack")
    ]
    assert save_school_meals(photo_source, photo_rows, photo_job) == 3
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT meal FROM school_meal WHERE confirming_job_id = %s ORDER BY meal",
            (photo_job,),
        )
        assert cursor.fetchall() == (("dinner",), ("lunch",), ("snack",))
    print("MySQL school meals: photo lunch, dinner and snack stored separately.")


if __name__ == "__main__":
    main()
