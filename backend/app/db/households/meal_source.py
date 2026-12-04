"""One selected school-meal source per household."""

from contextlib import closing
from dataclasses import dataclass
from unicodedata import normalize

from pymysql.connections import Connection


class MealSourceNotFound(Exception):
    """The caller has no active membership in the household."""


class MealSourceForbidden(Exception):
    """The caller is a member without permission to change the source."""


class MealSourceVersionConflict(Exception):
    """The source changed after the client read it."""


@dataclass(frozen=True)
class MealSource:
    kind: str
    institution_name: str
    source_id: str


def normalize_institution_name(name: str) -> str:
    return normalize("NFC", " ".join(name.split()))


def photo_source_id(institution_name: str) -> str:
    return f"photo:{normalize_institution_name(institution_name)}"


def read_meal_source(
    connection: Connection, *, household_id: str, lock: bool = False
) -> tuple[int, MealSource | None]:
    """Read the source, optionally holding its household lock until the caller commits."""
    with closing(connection.cursor()) as cursor:
        if lock:
            # Synchronize with source updates even when no source row exists yet.
            cursor.execute("SELECT id FROM household WHERE id = %s FOR SHARE", (household_id,))
            cursor.fetchone()
        locking_clause = " FOR SHARE" if lock else ""
        cursor.execute(
            "SELECT version, kind, institution_name, source_id "
            f"FROM household_meal_source WHERE household_id = %s{locking_clause}",
            (household_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return 0, None
    version, kind, name, source_id = row
    return version, MealSource(kind, name, source_id)


def update_meal_source(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    expected_version: int,
    source: MealSource,
) -> tuple[int, MealSource]:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
                FOR SHARE
                """,
                (household_id, user_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise MealSourceNotFound
            if membership[0] != "parent":
                raise MealSourceForbidden

            # Lock the household even when there is no source row yet.
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
            version, current = read_meal_source(connection, household_id=household_id)
            if version != expected_version:
                raise MealSourceVersionConflict
            if source != current:
                version += 1
                cursor.execute(
                    """
                    INSERT INTO household_meal_source
                        (household_id, kind, institution_name, source_id, version, updated_at)
                    VALUES (%s, %s, %s, %s, %s, UTC_TIMESTAMP(6)) AS updated
                    ON DUPLICATE KEY UPDATE kind = updated.kind,
                        institution_name = updated.institution_name, source_id = updated.source_id,
                        version = updated.version, updated_at = updated.updated_at
                    """,
                    (household_id, source.kind, source.institution_name, source.source_id, version),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return version, source
