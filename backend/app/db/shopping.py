"""Approved-plan shopping items and explicit partner link requests."""

import json
from contextlib import closing, contextmanager
from datetime import timezone
from typing import Any
from uuid import uuid4

from app.db.households.consents import read_current_consent


class ItemNotFound(Exception):
    pass


class VersionConflict(Exception):
    pass


class PartnerConsentRequired(Exception):
    pass


def insert_plan_items(cursor, *, household_id: str, plan_id: str, result: dict[str, Any]) -> None:
    if result["status"] != "approved" or not result.get("to_buy"):
        return
    ingredients = {row["ingredient_id"]: row for row in result["ingredients"]}
    values = []
    for ingredient_id in dict.fromkeys(result["to_buy"]):
        row = ingredients[ingredient_id]
        ingredient = {key: row[key] for key in ("name", "unit", "need_min", "need_max")}
        values.append(
            (
                str(uuid4()),
                plan_id,
                household_id,
                ingredient_id,
                json.dumps(ingredient, allow_nan=False),
            )
        )
    cursor.executemany(
        "INSERT INTO shopping_item "
        "(id, plan_id, household_id, ingredient_id, ingredient, created_at) "
        "VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6))",
        values,
    )


_COLUMNS = "id, plan_id, ingredient_id, ingredient, purchased, version, created_at"


def _item(row):
    item_id, plan, ingredient_id, ingredient, purchased, version, created = row
    return {
        **json.loads(ingredient),
        "item_id": item_id,
        "plan_id": plan,
        "ingredient_id": ingredient_id,
        "purchased": bool(purchased),
        "version": version,
        "created_at": created.replace(tzinfo=timezone.utc),
    }


def list_items(connection, household_id, *, before, limit):
    params = [household_id]
    where = "household_id = %s"
    if before:
        created, item_id = before
        where += " AND (created_at < %s OR (created_at = %s AND id < %s))"
        params.extend((created, created, item_id))
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM shopping_item WHERE {where} "
            "ORDER BY created_at DESC, id DESC LIMIT %s",
            (*params, limit),
        )
        return [_item(row) for row in cursor.fetchall()]


@contextmanager
def _transaction(connection):
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            yield cursor
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def update_item(connection, household_id, item_id, *, purchased, expected_version):
    with _transaction(connection) as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM shopping_item WHERE household_id = %s AND id = %s FOR UPDATE",
            (household_id, item_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise ItemNotFound
        item = _item(row)
        if item["version"] != expected_version:
            raise VersionConflict
        if item["purchased"] != purchased:
            cursor.execute(
                "UPDATE shopping_item SET purchased = %s, version = version + 1 WHERE id = %s",
                (purchased, item_id),
            )
            item.update(purchased=purchased, version=expected_version + 1)
        return item


def request_partner_link(connection, household_id, item_id):
    with _transaction(connection) as cursor:
        # Consent edits also lock the household before changing the latest choice.
        cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
        cursor.fetchone()
        cursor.execute(
            "SELECT 1 FROM shopping_item WHERE household_id = %s AND id = %s",
            (household_id, item_id),
        )
        if cursor.fetchone() is None:
            raise ItemNotFound
        choices = read_current_consent(cursor, household_id).choices
        if not choices.service_use or not choices.partner_display:
            raise PartnerConsentRequired
        event_id = str(uuid4())
        cursor.execute(
            "INSERT INTO shopping_partner_request VALUES (%s, %s, UTC_TIMESTAMP(6))",
            (event_id, item_id),
        )
        return event_id
