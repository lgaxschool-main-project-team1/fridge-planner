"""#309: only households that agree now are added up. Everything is rolled back."""

import json
from contextlib import closing
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.meal_records import read_shared_taste_records
from app.planning.meal_records import challenge_success_rates

DAY = "2026-12-01"


def add_household(cursor, menu_id, consents, record):
    """``consents``: product_improvement per consent version, oldest first."""
    household, user, child, plan = (str(uuid4()) for _ in range(4))
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (user,))
    cursor.execute("INSERT INTO household (id, display_name) VALUES (%s, 'smoke')", (household,))
    for version, shared in enumerate(consents, 1):
        cursor.execute(
            "INSERT INTO household_consent_history (household_id, version, service_use,"
            " allergy_sensitive_data, product_improvement, partner_display, changed_by,"
            " changed_at) VALUES (%s, %s, 1, 0, %s, 0, %s, UTC_TIMESTAMP(6))",
            (household, version, shared, user),
        )
    cursor.execute(
        "INSERT INTO dinner_plan (id, source_job_id, household_id, meal_date, version,"
        " approved_by, approved_at, result) VALUES (%s, %s, %s, %s, 1, %s, UTC_TIMESTAMP(6), %s)",
        (plan, str(uuid4()), household, DAY, user, json.dumps({"menu": {"menu_id": menu_id}})),
    )
    cursor.execute(
        "INSERT INTO meal_record (household_id, child_id, meal_date, revision, record)"
        " VALUES (%s, %s, %s, 1, %s)",
        (household, child, DAY, json.dumps({"plan_id": plan, "vegetable": "당근", **record})),
    )


menu = f"smoke-{uuid4()}"
with open_mysql() as connection:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            for n in range(5):
                answer = {"status": "confirmed", "tasted_knowingly": n > 0}
                add_household(cursor, menu, [0, 1], answer)
            tasted = {"status": "confirmed", "tasted_knowingly": True}
            add_household(cursor, menu, [1, 0], tasted)  # turned it off later
            add_household(cursor, menu, [0], tasted)  # never agreed
            add_household(cursor, menu, [1], {**tasted, "tasted_knowingly": None})  # unknown
            add_household(cursor, menu, [1], {"status": "not_eaten", "tasted_knowingly": None})
        rows = [row for row in read_shared_taste_records(connection) if row["menu_id"] == menu]
    finally:
        connection.rollback()

assert challenge_success_rates(rows) == [
    {
        "menu_id": menu,
        "vegetable": "당근",
        "households": 5,
        "recorded": 5,
        "tasted": 4,
        "rate": 0.8,
    }
], rows
print("Shared challenge taste records ok.")
