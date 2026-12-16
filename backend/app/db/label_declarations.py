"""A8 parent label declarations (#400): the parent checks the product at home.

No product data is stored for these products. The server gives each pending
ingredient a per-job product ID that carries the household profile version, so a
declaration made before an allergy change never matches the plan rechecked after it.
"""

import re
from collections.abc import Iterable, Mapping
from contextlib import closing
from datetime import datetime
from typing import Any

from pymysql.connections import Connection

FAMILY_PREFIX = "family:"
PROOF_PREFIX = "family-proof:"
_FAMILY_ID = re.compile(r"family:([0-9a-f-]{36}):([A-Za-z0-9_.-]{1,128}):p([0-9]{1,10})")


def family_product_id(job_id: str, ingredient_id: str, profile_version: int) -> str:
    return f"{FAMILY_PREFIX}{job_id}:{ingredient_id}:p{profile_version}"


def family_proof_id(product_id: str) -> str:
    return f"{PROOF_PREFIX}{product_id}"


def parse_family_product_id(product_id: Any) -> tuple[str, str, int] | None:
    """Return (job_id, ingredient_id, profile_version), or None if not a family ID."""
    if not isinstance(product_id, str):
        return None
    match = _FAMILY_ID.fullmatch(product_id)
    if match is None:
        return None
    return match.group(1), match.group(2), int(match.group(3))


def read_profile_version(cursor, household_id: str) -> int:
    """Read the current version in a transaction already holding the household lock."""
    cursor.execute(
        "SELECT version FROM household_profile WHERE household_id = %s FOR SHARE", (household_id,)
    )
    row = cursor.fetchone()
    return int(row[0]) if row is not None and row[0] is not None else 0


def record_declarations(
    cursor,
    *,
    household_id: str,
    job_id: str,
    actor_id: str,
    declarations: Iterable[tuple[str, int]],
    now: datetime,
) -> None:
    """Save (ingredient_id, profile_version) rows once. A repeat keeps the first row."""
    for ingredient_id, profile_version in declarations:
        cursor.execute(
            """
            INSERT INTO dinner_label_declaration
                (job_id, ingredient_id, profile_version, household_id, confirmed_by, confirmed_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE job_id = job_id
            """,
            (job_id, ingredient_id, profile_version, household_id, actor_id, now),
        )


def family_declarations(
    answers: Iterable[Mapping[str, Any]], *, job_id: str
) -> list[tuple[str, int]]:
    """Family-product ``label_checked_ok`` answers of this job as declaration rows.

    Raises ``ValueError`` when an answer names a family product of another job or
    ingredient, or a proof ID that is not this product's.
    """
    rows = []
    for answer in answers:
        if answer.get("resolution") != "label_checked_ok":
            continue
        product_id = answer.get("product_id")
        if not isinstance(product_id, str) or not product_id.startswith(FAMILY_PREFIX):
            continue
        parsed = parse_family_product_id(product_id)
        if parsed is None or parsed[0] != job_id or parsed[1] != answer.get("ingredient_id"):
            raise ValueError("family product does not belong to this job ingredient")
        if answer.get("proof_id") != family_proof_id(product_id):
            raise ValueError("family proof does not match the product")
        rows.append((parsed[1], parsed[2]))
    return rows


def read_label_context(
    connection: Connection,
    *,
    household_id: str,
    job_id: str,
    ingredient_ids: Iterable[str],
    profile_version: int,
) -> dict[str, Any]:
    """``load_label_context`` for parent declarations at the current profile version.

    ``allergens: []`` in a proof means the parent found none of the allergens
    registered in that profile version on the label, not that the product has none.
    """
    ids = sorted(set(ingredient_ids))
    with closing(connection.cursor()) as cursor:
        version = profile_version
        declared: set[str] = set()
        if ids:
            marks = ", ".join(["%s"] * len(ids))
            cursor.execute(
                "SELECT ingredient_id FROM dinner_label_declaration "  # noqa: S608
                f"WHERE job_id = %s AND household_id = %s AND profile_version = %s "
                f"AND ingredient_id IN ({marks})",
                (job_id, household_id, version, *ids),
            )
            declared = {row[0] for row in cursor.fetchall()}
    current = {
        ingredient_id: family_product_id(job_id, ingredient_id, version) for ingredient_id in ids
    }
    proofs = {
        family_proof_id(current[ingredient_id]): {
            "product_id": current[ingredient_id],
            "ingredient_id": ingredient_id,
            "status": "confirmed",
            "allergens": [],
            "basis": "parent_declaration",
        }
        for ingredient_id in sorted(declared)
    }
    return {"current_product_ids": current, "product_facts": {}, "label_proofs": proofs}
