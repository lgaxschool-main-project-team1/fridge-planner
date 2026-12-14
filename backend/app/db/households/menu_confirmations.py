"""Persist one parent-confirmed menu revision per household."""

import json
from collections.abc import Callable, Sequence
from contextlib import closing
from hashlib import sha256
from typing import NamedTuple

from pymysql.connections import Connection

from app.db.households.profiles import ProfileForbidden, ProfileNotFound, read_profile_menu_snapshot
from app.db.idempotency import claim_request_key, save_request_result
from app.jobs.creation import IdempotencyConflict


class MenuConfirmationVersionConflict(Exception):
    pass


class StoredMenuConfirmation(NamedTuple):
    menu_version: int
    profile_version: int
    version: int


def read_menu_confirmations(
    connection: Connection, household_id: str, menu_ids: Sequence[str]
) -> dict[str, StoredMenuConfirmation]:
    if not menu_ids:
        return {}
    placeholders = ", ".join(["%s"] * len(menu_ids))
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"""
            SELECT menu_id, menu_version, profile_version, version
            FROM household_menu_confirmation
            WHERE household_id=%s AND menu_id IN ({placeholders})
            """,
            (household_id, *menu_ids),
        )
        return {menu_id: StoredMenuConfirmation(*row) for menu_id, *row in cursor.fetchall()}


def read_confirmed_menus(connection: Connection, household_id: str) -> dict[str, int]:
    """Menu ID to confirmed menu version, only for the current family profile version.

    Recommendation input (#386): a profile change leaves the record out, the same
    rule as ``menu_confirmation_state``. Menu version and open checks are compared
    by R3 ``rank_menus``, which knows today's menu and conditions.
    """
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT c.menu_id, c.menu_version
            FROM household_menu_confirmation AS c
            LEFT JOIN household_profile AS p ON p.household_id = c.household_id
            WHERE c.household_id=%s AND c.profile_version = COALESCE(p.version, 0)
            """,
            (household_id,),
        )
        return dict(cursor.fetchall())


def menu_confirmation_state(
    stored: StoredMenuConfirmation | None, menu_version: int, profile_version: int, *, blocked: bool
) -> dict:
    if stored is None:
        return {"status": "not_confirmed", "version": 0, "confirmed_menu_version": None}
    current = stored.menu_version == menu_version and stored.profile_version == profile_version
    return {
        "status": "confirmed" if current and not blocked else "reconfirm_required",
        "version": stored.version,
        "confirmed_menu_version": stored.menu_version,
    }


def save_menu_confirmation(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    menu_id: str,
    request_key: str,
    request: dict,
    validate: Callable[[dict], None],
) -> dict:
    """Validate under the household lock used by profile writes and consent changes."""
    scope = (
        user_id,
        household_id,
        f"/v1/households/{{hid}}/menus/{menu_id}/confirmation",
        request_key,
    )
    digest = sha256(json.dumps(request, sort_keys=True, separators=(",", ":")).encode()).digest()
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id=%s AND user_id=%s AND revoked_at IS NULL
                FOR SHARE
                """,
                (household_id, user_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise ProfileNotFound
            if membership != ("parent",):
                raise ProfileForbidden
            cursor.execute("SELECT id FROM household WHERE id=%s FOR UPDATE", (household_id,))
            cursor.fetchone()
            stored_digest, replay = claim_request_key(cursor, scope, digest)
            if stored_digest != digest:
                raise IdempotencyConflict
            if replay is not None:
                connection.commit()
                return json.loads(replay)

            profile_version, conditions = read_profile_menu_snapshot(
                connection, household_id=household_id
            )
            current = read_menu_confirmations(connection, household_id, [menu_id]).get(menu_id)
            version = current.version if current else 0
            if (
                profile_version != request["expected_profile_version"]
                or version != request["expected_version"]
            ):
                raise MenuConfirmationVersionConflict

            validate(conditions)
            menu_version = request["menu_version"]
            cursor.execute(
                """
                INSERT INTO household_menu_confirmation
                    (household_id, menu_id, menu_version, profile_version, version,
                     confirmed_by, confirmed_at)
                VALUES (%s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6)) AS new
                ON DUPLICATE KEY UPDATE menu_version=new.menu_version,
                    profile_version=new.profile_version, version=new.version,
                    confirmed_by=new.confirmed_by, confirmed_at=new.confirmed_at
                """,
                (household_id, menu_id, menu_version, profile_version, version + 1, user_id),
            )
            result = {
                "menu_id": menu_id,
                "menu_version": menu_version,
                "profile_version": profile_version,
                "confirmation": {
                    "status": "confirmed",
                    "version": version + 1,
                    "confirmed_menu_version": menu_version,
                },
            }
            save_request_result(cursor, scope, result)
        connection.commit()
        return result
    except Exception:
        connection.rollback()
        raise
