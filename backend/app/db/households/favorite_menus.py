"""Read and replace the ordered favorite menu IDs for a household."""

import json
from collections.abc import Collection
from contextlib import closing

from pymysql.connections import Connection

from app.db.households.profiles import ProfileForbidden, ProfileNotFound


class FavoriteMenuVersionConflict(Exception):
    pass


class FavoriteMenuHidden(Exception):
    """A menu taken off the list can stay a favorite but not become one."""

    def __init__(self, menu_ids: Collection[str] = ()):
        super().__init__("A hidden menu cannot be newly selected")
        self.menu_ids = tuple(menu_ids)


def read_favorite_menus(connection: Connection, household_id: str) -> tuple[int, list[str]]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT version, menu_ids FROM household_favorite_menus WHERE household_id=%s",
            (household_id,),
        )
        row = cursor.fetchone()
    return (0, []) if row is None else (row[0], json.loads(row[1]))


def replace_favorite_menus(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    expected_version: int,
    menu_ids: list[str],
    hidden_ids: Collection[str] = (),
) -> tuple[int, list[str]]:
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
            version, current = read_favorite_menus(connection, household_id)
            if version != expected_version:
                raise FavoriteMenuVersionConflict
            blocked = set(menu_ids).intersection(hidden_ids) - set(current)
            if blocked:
                raise FavoriteMenuHidden(blocked)
            if current != menu_ids:
                version += 1
                cursor.execute(
                    """
                    INSERT INTO household_favorite_menus
                        (household_id, menu_ids, version, updated_at)
                    VALUES (%s, %s, %s, UTC_TIMESTAMP(6)) AS new
                    ON DUPLICATE KEY UPDATE menu_ids=new.menu_ids, version=new.version,
                        updated_at=new.updated_at
                    """,
                    (household_id, json.dumps(menu_ids), version),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return version, menu_ids
