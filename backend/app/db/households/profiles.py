import json
from contextlib import closing
from functools import cache
from typing import Any

from pymysql.connections import Connection

from app.db.households.consents import read_current_consent
from app.planning import allergens
from app.planning.catalog import Catalog, load_catalog
from app.planning.conditions import DEFAULT_SERVINGS


class ProfileNotFound(Exception):
    pass


class ProfileForbidden(Exception):
    pass


class ProfileVersionConflict(Exception):
    pass


class AllergyConsentRequired(Exception):
    pass


class ProfileMemberMismatch(Exception):
    pass


class UnknownProfileIngredient(Exception):
    def __init__(self, positions: list[tuple[int, int]]) -> None:
        super().__init__("Unrecognized profile allergy ingredient")
        self.positions = positions


@cache
def _profile_catalog() -> Catalog:
    return load_catalog()


def _split_allergy_ingredients(values: set[str]) -> tuple[list[str], list[str]]:
    standard = []
    exclusions = []
    for value in sorted(values):
        try:
            allergens.normalize(value)
        except allergens.UnknownAllergen:
            # Keep legacy unknown values in the exclusions field so planning still holds.
            exclusions.append(value)
        else:
            standard.append(value)
    return standard, exclusions


_READ_PROFILE = """
SELECT p.version, p.profile,
       CASE WHEN COALESCE((
           SELECT c.service_use AND c.allergy_sensitive_data FROM household_consent_history AS c
           WHERE c.household_id = h.id ORDER BY c.version DESC LIMIT 1
       ), 0) = 1 THEN p.allergies ELSE NULL END
FROM household AS h LEFT JOIN household_profile AS p ON p.household_id = h.id
WHERE h.id = %s
"""


def _decode(row: tuple) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    version, profile, allergies = row
    return (
        version or 0,
        json.loads(profile) if profile is not None else {"members": [], "adult_goal": None},
        json.loads(allergies) if allergies is not None else [],
    )


def _require_parent(cursor, household_id: str, user_id: str, *, lock: bool) -> None:
    query = """
    SELECT role FROM household_membership
    WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
    """
    cursor.execute(query + ("FOR UPDATE" if lock else "FOR SHARE"), (household_id, user_id))
    membership = cursor.fetchone()
    if membership is None:
        raise ProfileNotFound
    if membership[0] != "parent":
        raise ProfileForbidden


def read_household_profile(connection: Connection, *, household_id: str, user_id: str) -> tuple:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            _require_parent(cursor, household_id, user_id, lock=False)
            cursor.execute(_READ_PROFILE, (household_id,))
            result = _decode(cursor.fetchone())
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return result


def update_household_profile(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    expected_version: int,
    changes: dict[str, Any],
) -> tuple:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            _require_parent(cursor, household_id, user_id, lock=True)
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
            cursor.execute(_READ_PROFILE, (household_id,))
            version, profile, allergies = _decode(cursor.fetchone())
            if version != expected_version:
                raise ProfileVersionConflict
            if "allergies" in changes:
                consents = read_current_consent(cursor, household_id).choices
                if not (consents.service_use and consents.allergy_sensitive_data):
                    raise AllergyConsentRequired
                allergies = changes["allergies"]
            profile = {
                **profile,
                **{key: value for key, value in changes.items() if key != "allergies"},
            }
            member_ids = {member["member_id"] for member in profile["members"]}
            if "allergies" in changes and any(
                row["member_id"] not in member_ids for row in allergies
            ):
                raise ProfileMemberMismatch
            if "allergies" in changes:
                _, exclusions = _split_allergy_ingredients(
                    {value for row in allergies for value in row["ingredients"]}
                )
                invalid = {
                    value for value in exclusions if _profile_catalog().id_for_name(value) is None
                }
                if invalid:
                    raise UnknownProfileIngredient(
                        [
                            (member_index, ingredient_index)
                            for member_index, row in enumerate(allergies)
                            for ingredient_index, value in enumerate(row["ingredients"])
                            if value in invalid
                        ]
                    )
            allergies = [row for row in allergies if row["member_id"] in member_ids]
            version += 1
            cursor.execute(
                """
                INSERT INTO household_profile (household_id, version, profile, allergies)
                VALUES (%s, %s, %s, %s) AS updated
                ON DUPLICATE KEY UPDATE version = updated.version, profile = updated.profile,
                                        allergies = updated.allergies
                """,
                (
                    household_id,
                    version,
                    json.dumps(profile),
                    json.dumps(allergies) if allergies else None,
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return version, profile, allergies


def read_recommendation_child_ids(connection: Connection, *, household_id: str) -> list[str]:
    """Read the IDs of currently registered children in profile order."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT profile FROM household_profile WHERE household_id=%s", (household_id,)
        )
        row = cursor.fetchone()
    if not row or row[0] is None:
        return []
    members = json.loads(row[0])["members"]
    if not isinstance(members, list):
        raise ValueError("Invalid stored profile member list")
    return [member["member_id"] for member in members if member["kind"] == "child"]


def read_profile_menu_conditions(connection: Connection, *, household_id: str) -> dict[str, Any]:
    """Read the consent-filtered profile fields needed by the Graph A context tool."""
    _, conditions = read_profile_menu_snapshot(connection, household_id=household_id)
    return conditions


def read_profile_menu_snapshot(
    connection: Connection, *, household_id: str
) -> tuple[int, dict[str, Any]]:
    """Read one consent-filtered profile snapshot and the version used to build it."""
    with closing(connection.cursor()) as cursor:
        cursor.execute(_READ_PROFILE, (household_id,))
        row = cursor.fetchone()
    if row is None:
        raise ProfileNotFound
    version, profile, allergies = _decode(row)
    members = profile["members"]
    known_ids = {row["member_id"] for row in allergies if row["status"] != "unknown"}
    all_known = bool(members) and known_ids == {member["member_id"] for member in members}
    standard, exclusions = _split_allergy_ingredients(
        {item for row in allergies for item in row["ingredients"]}
    )
    conditions: dict[str, Any] = {
        "allergy_status": "known" if all_known else "unknown",
        "allergies": standard,
    }
    if exclusions:
        conditions["required_exclusions"] = exclusions
    if members:
        conditions["servings"] = {
            "adults": sum(member["kind"] == "adult" for member in members)
            or DEFAULT_SERVINGS["adults"],
            "children": sum(member["kind"] == "child" for member in members),
        }
        # Picks the child's-portion guide band (#501). A child saved without an age is
        # skipped, so the guide falls back to the youngest band instead of failing.
        conditions["child_ages"] = [
            member["age"]
            for member in members
            if member["kind"] == "child" and isinstance(member.get("age"), int)
        ]
    return version, conditions
