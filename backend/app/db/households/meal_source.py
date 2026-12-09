"""One selected school-meal source per child (siblings may attend different institutions)."""

from contextlib import closing
from dataclasses import dataclass
from unicodedata import normalize
from uuid import UUID

from pymysql.connections import Connection

from app.db.households.profiles import read_recommendation_child_ids


class MealSourceNotFound(Exception):
    """The caller has no active membership in the household."""


class MealSourceForbidden(Exception):
    """The caller is a member without permission to change the source."""


class MealSourceChildNotFound(Exception):
    """The child is not registered in the household profile."""


class MealSourceProfileInvalid(Exception):
    """The stored household profile cannot be read to identify its children."""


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


def read_child_meal_source(
    connection: Connection, *, household_id: str, child_id: str
) -> tuple[int, MealSource | None]:
    """Read one child's source. A child without a row has version 0 and no source."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT version, kind, institution_name, source_id "
            "FROM child_meal_source WHERE household_id = %s AND child_id = %s",
            (household_id, child_id),
        )
        row = cursor.fetchone()
    if row is None:
        return 0, None
    version, kind, name, source_id = row
    return version, MealSource(kind, name, source_id)


def _source_rows(connection: Connection, household_id: str) -> dict[str, tuple]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT child_id, version, kind, institution_name, source_id "
            "FROM child_meal_source WHERE household_id = %s",
            (household_id,),
        )
        return {row[0]: row[1:] for row in cursor.fetchall()}


def _profile_child_ids(connection: Connection, household_id: str) -> list[str]:
    try:
        child_ids = read_recommendation_child_ids(connection, household_id=household_id)
        validated_ids = []
        for child_id in child_ids:
            if not isinstance(child_id, str):
                raise TypeError("Stored child ID must be a string")
            validated_ids.append(str(UUID(child_id)))
        return validated_ids
    except (KeyError, TypeError, ValueError):
        raise MealSourceProfileInvalid from None


def read_child_meal_sources(
    connection: Connection, *, household_id: str
) -> list[tuple[str, int, MealSource | None]]:
    """Every registered child in profile order, with its version and source.

    Rows of children removed from the profile are ignored.
    """
    child_ids = _profile_child_ids(connection, household_id)
    rows = _source_rows(connection, household_id)
    result = []
    for child_id in child_ids:
        row = rows.get(child_id)
        if row is None:
            result.append((child_id, 0, None))
        else:
            version, kind, name, source_id = row
            result.append((child_id, version, MealSource(kind, name, source_id)))
    return result


def read_child_meal_source_ids(
    connection: Connection, *, household_id: str, child_ids: list[str]
) -> dict[str, str]:
    """Source IDs of the given children that have one (graph A and weekly balance)."""
    if not child_ids:
        return {}
    rows = _source_rows(connection, household_id)
    return {child_id: rows[child_id][3] for child_id in child_ids if child_id in rows}


def require_meal_source_child(connection: Connection, household_id: str, child_id: str) -> None:
    if child_id not in _profile_child_ids(connection, household_id):
        raise MealSourceChildNotFound


def update_child_meal_source(
    connection: Connection,
    *,
    household_id: str,
    child_id: str,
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

            # Lock the household even when there is no source row yet. Imports take
            # the same lock, so a job never starts with a source that is being changed.
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
        require_meal_source_child(connection, household_id, child_id)
        version, current = read_child_meal_source(
            connection, household_id=household_id, child_id=child_id
        )
        if version != expected_version:
            raise MealSourceVersionConflict
        if source != current:
            version += 1
            with closing(connection.cursor()) as cursor:
                cursor.execute(
                    """
                    INSERT INTO child_meal_source
                        (household_id, child_id, kind, institution_name, source_id,
                         version, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6)) AS updated
                    ON DUPLICATE KEY UPDATE kind = updated.kind,
                        institution_name = updated.institution_name,
                        source_id = updated.source_id,
                        version = updated.version, updated_at = updated.updated_at
                    """,
                    (
                        household_id,
                        child_id,
                        source.kind,
                        source.institution_name,
                        source.source_id,
                        version,
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return version, source
