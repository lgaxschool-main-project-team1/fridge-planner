"""Parent stock confirmations and recipe-use estimates."""

import json
import os
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pymysql.connections import Connection

from app.db.dinner_plans import read_dinner_plan
from app.db.households.profiles import ProfileForbidden, ProfileNotFound
from app.planning.quantities import exact_recipe_stock_amounts

RECENT_FOR = timedelta(hours=24)


def stock_never_stale() -> bool:
    """R6 decision (2026-12-15, #125 (가)): with video in/out updates (LG fridge camera
    proposal) a parent-confirmed row stays current until the next confirmation or video.

    ``ONEEAT_STOCK_NO_EXPIRY=on`` turns the 24-hour window off for the stock screen, A5
    and ranking alike. Recipe-use estimates stay ``estimated``. Default off.
    """
    return os.environ.get("ONEEAT_STOCK_NO_EXPIRY", "").strip().lower() == "on"


_SEOUL = ZoneInfo("Asia/Seoul")
_STOCK_COLUMNS = (
    "ingredient_id, present, checked_at, version, "
    "quantity_value, quantity_unit, quantity_checked_at, quantity_estimated, quantity_estimated_at"
)


@dataclass(frozen=True)
class StockEntry:
    ingredient_id: str
    present: bool
    checked_at: datetime
    version: int
    origin: Literal["parent"] = "parent"
    quantity: Decimal | None = None
    quantity_unit: str | None = None
    quantity_checked_at: datetime | None = None
    quantity_estimated: bool = False
    quantity_estimated_at: datetime | None = None

    def state_at(self, now: datetime) -> Literal["recent", "stale", "estimated"]:
        if self.quantity_estimated and (
            self.quantity_estimated_at is None or self.checked_at <= self.quantity_estimated_at
        ):
            return "estimated"
        if stock_never_stale():
            return "recent"
        age = now - self.checked_at
        return "recent" if timedelta(0) <= age < RECENT_FOR else "stale"


class StockVersionConflict(Exception):
    """Another parent updated this ingredient after the client's last read."""


class RecipeStockUseUnavailable(Exception):
    """Only a recipe approved for today's meal on the same date can be applied."""


def _entry(row: tuple) -> StockEntry:
    ingredient_id, present, checked_at, version, amount, unit, measured, estimated, estimated_at = (
        row
    )
    return StockEntry(
        ingredient_id,
        bool(present),
        checked_at.replace(tzinfo=UTC),
        version,
        quantity=amount,
        quantity_unit=unit,
        quantity_checked_at=measured.replace(tzinfo=UTC) if measured else None,
        quantity_estimated=bool(estimated),
        quantity_estimated_at=estimated_at.replace(tzinfo=UTC) if estimated_at else None,
    )


def lock_parent_household(cursor, household_id: str, user_id: str) -> None:
    cursor.execute(
        "SELECT role FROM household_membership "
        "WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL FOR SHARE",
        (household_id, user_id),
    )
    membership = cursor.fetchone()
    if membership is None:
        raise ProfileNotFound
    if membership[0] != "parent":
        raise ProfileForbidden
    cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
    cursor.fetchone()


def read_stock(connection: Connection, household_id: str) -> list[StockEntry]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {_STOCK_COLUMNS} FROM household_ingredient_stock "
            "WHERE household_id = %s ORDER BY ingredient_id",
            (household_id,),
        )
        return [_entry(row) for row in cursor.fetchall()]


def write_stock(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    ingredient_id: str,
    present: bool,
    expected_version: int,
    amount: tuple[Decimal, str] | None = None,
) -> StockEntry:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            lock_parent_household(cursor, household_id, user_id)
            cursor.execute(
                "SELECT version FROM household_ingredient_stock "
                "WHERE household_id = %s AND ingredient_id = %s",
                (household_id, ingredient_id),
            )
            current = cursor.fetchone()
            version = current[0] if current else 0
            if expected_version != version:
                raise StockVersionConflict
            quantity, unit = amount if amount is not None else (None, None)
            cursor.execute(
                """
                INSERT INTO household_ingredient_stock
                    (household_id, ingredient_id, present, checked_at, version,
                     quantity_value, quantity_unit, quantity_checked_at, quantity_estimated)
                VALUES (%s, %s, %s, UTC_TIMESTAMP(6), %s,
                        %s, %s, IF(%s IS NULL, NULL, UTC_TIMESTAMP(6)), FALSE) AS updated
                ON DUPLICATE KEY UPDATE present = updated.present,
                    checked_at = updated.checked_at, version = updated.version,
                    quantity_value = IF(updated.present AND updated.quantity_checked_at IS NULL,
                                        household_ingredient_stock.quantity_value,
                                        updated.quantity_value),
                    quantity_unit = IF(updated.present AND updated.quantity_checked_at IS NULL,
                                       household_ingredient_stock.quantity_unit,
                                       updated.quantity_unit),
                    quantity_estimated = IF(updated.present AND updated.quantity_checked_at IS NULL,
                                            household_ingredient_stock.quantity_estimated, FALSE),
                    quantity_estimated_at = IF(
                        updated.present AND updated.quantity_checked_at IS NULL,
                        household_ingredient_stock.quantity_estimated_at, NULL),
                    quantity_checked_at = IF(
                        updated.present AND updated.quantity_checked_at IS NULL,
                        household_ingredient_stock.quantity_checked_at, updated.quantity_checked_at)
                """,
                (household_id, ingredient_id, present, version + 1, quantity, unit, quantity),
            )
            if not present:
                # #368: a parent's "없어요" ends every package of this ingredient, so
                # their printed dates must not come back when it is bought again. The
                # rows stay as ended (no label) so a late retry of an old package PUT
                # is refused instead of recreating it.
                cursor.execute(
                    "UPDATE household_stock_package "
                    "SET ended_at = UTC_TIMESTAMP(6), label_kind = NULL, label_date = NULL "
                    "WHERE household_id = %s AND ingredient_id = %s AND ended_at IS NULL",
                    (household_id, ingredient_id),
                )
            cursor.execute(
                f"SELECT {_STOCK_COLUMNS} FROM household_ingredient_stock "
                "WHERE household_id = %s AND ingredient_id = %s",
                (household_id, ingredient_id),
            )
            entry = _entry(cursor.fetchone())
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return entry


def read_recipe_stock_use(connection: Connection, household_id: str, plan_id: str) -> dict | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT use_record.receipt FROM dinner_plan AS plan "
            "LEFT JOIN household_recipe_stock_use AS use_record ON use_record.plan_id = plan.id "
            "WHERE plan.household_id = %s AND plan.id = %s",
            (household_id, plan_id),
        )
        row = cursor.fetchone()
    if row is None:
        raise ProfileNotFound
    return json.loads(row[0]) if row[0] else None


def apply_recipe_stock_use(
    connection: Connection, *, household_id: str, user_id: str, plan_id: str, today: date
) -> dict:
    """Record an explicit cooking confirmation and apply each exact use at most once."""
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            lock_parent_household(cursor, household_id, user_id)
            previous = read_recipe_stock_use(connection, household_id, plan_id)
            if previous is not None:
                result = previous
            else:
                plan = read_dinner_plan(connection, household_id, plan_id)
                if plan is None:
                    raise ProfileNotFound
                if (
                    plan.get("status") != "approved"
                    or plan["meal_date"] != today
                    or plan["approved_at"].astimezone(_SEOUL).date() != today
                ):
                    raise RecipeStockUseUnavailable
                amounts = exact_recipe_stock_amounts(plan.get("ingredients") or [])
                entries = {
                    entry.ingredient_id: entry for entry in read_stock(connection, household_id)
                }
                deductions = []
                for ingredient_id, (used, unit) in amounts.items():
                    entry = entries.get(ingredient_id)
                    if (
                        entry is None
                        or not entry.present
                        or entry.quantity is None
                        or entry.quantity_unit != unit
                        or entry.quantity < used
                        or entry.quantity_checked_at is None
                        or entry.quantity_checked_at > plan["approved_at"]
                    ):
                        continue
                    remaining = entry.quantity - used
                    cursor.execute(
                        "UPDATE household_ingredient_stock SET quantity_value = %s, "
                        "quantity_estimated = TRUE, quantity_estimated_at = UTC_TIMESTAMP(6), "
                        "version = version + 1 "
                        "WHERE household_id = %s AND ingredient_id = %s",
                        (remaining, household_id, ingredient_id),
                    )
                    deductions.append(
                        {
                            "ingredient_id": ingredient_id,
                            "unit": unit,
                            "used": float(used),
                            "remaining": float(remaining),
                        }
                    )
                result = {"plan_id": plan_id, "deductions": deductions}
                cursor.execute(
                    "INSERT INTO household_recipe_stock_use (plan_id, receipt) VALUES (%s, %s)",
                    (plan_id, json.dumps(result, allow_nan=False)),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return result
