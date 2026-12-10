"""Exercise stock use receipts, purchase exclusion and separate presence on MySQL."""

import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.db.connection import open_mysql
from app.db.households.stock import (
    RecipeStockUseUnavailable,
    apply_recipe_stock_use,
    read_recipe_stock_use,
    read_stock,
    write_stock,
)

household, parent = str(uuid4()), str(uuid4())
seoul = ZoneInfo("Asia/Seoul")
plan_dates = {}
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (parent,))
    cursor.execute(
        "INSERT INTO household (id, display_name) VALUES (%s, 'Stock smoke')",
        (household,),
    )
    cursor.execute(
        "INSERT INTO household_membership (household_id, user_id, role) VALUES (%s, %s, 'parent')",
        (household, parent),
    )

    def stock(ingredient, version, amount=None):
        return write_stock(
            connection,
            household_id=household,
            user_id=parent,
            ingredient_id=ingredient,
            present=True,
            expected_version=version,
            amount=amount,
        )

    def plan(rows, *, approval_age=timedelta()):
        plan_id = str(uuid4())
        cursor.execute("SELECT UTC_TIMESTAMP(6)")
        (reference_time,) = cursor.fetchone()
        plan_date = reference_time.replace(tzinfo=UTC).astimezone(seoul).date()
        plan_dates[plan_id] = plan_date
        cursor.execute(
            "INSERT INTO dinner_plan "
            "(id, source_job_id, household_id, meal_date, version, approved_by, approved_at, result) "
            "VALUES (%s, %s, %s, %s, 1, %s, %s, %s)",
            (
                plan_id,
                str(uuid4()),
                household,
                plan_date,
                parent,
                reference_time - approval_age,
                json.dumps({"status": "approved", "ingredients": rows}),
            ),
        )
        return plan_id

    def use(plan_id):
        return apply_recipe_stock_use(
            connection,
            household_id=household,
            user_id=parent,
            plan_id=plan_id,
            today=plan_dates[plan_id],
        )

    def amount(ingredient, unit, value, *, bought=False):
        return {
            "ingredient_id": ingredient,
            "unit": unit,
            "need_min": value,
            "need_max": value,
            "to_buy": bought,
        }

    stock("egg", 0, (Decimal(8), "개"))
    stock("tofu", 0, (Decimal(300), "g"))
    mixed = plan([amount("egg", "개", 2, bought=True), amount("tofu", "g", 150)])
    receipt = use(mixed)
    assert receipt["deductions"] == [
        {"ingredient_id": "tofu", "unit": "g", "used": 150, "remaining": 150}
    ]
    entries = {
        entry.ingredient_id: entry for entry in read_stock(connection, household)
    }
    assert entries["egg"].quantity == 8
    assert entries["tofu"].state_at(datetime.now(UTC)) == "estimated"
    reconfirmed = stock("tofu", entries["tofu"].version)
    assert reconfirmed.state_at(datetime.now(UTC)) == "recent"
    assert reconfirmed.quantity == 150 and reconfirmed.quantity_estimated

    empty = plan([amount("onion", "g", 20)])
    assert use(empty)["deductions"] == []
    stock("onion", 0, (Decimal(100), "g"))
    assert use(empty) == read_recipe_stock_use(connection, household, empty)
    assert use(empty)["deductions"] == []

    stale = plan([amount("egg", "개", 2)], approval_age=timedelta(days=1))
    try:
        use(stale)
    except RecipeStockUseUnavailable:
        pass
    else:
        raise AssertionError("yesterday's approval must not create a receipt")
    assert read_recipe_stock_use(connection, household, stale) is None

print(
    "PASS stock purchase exclusion, empty receipt replay, presence reconfirmation and KST approval"
)
