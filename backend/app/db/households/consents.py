from contextlib import closing
from dataclasses import dataclass

from pymysql.connections import Connection

_LATEST_CONSENT = """
SELECT version, service_use, allergy_sensitive_data, product_improvement, partner_display,
       policy_version
FROM household_consent_history
WHERE household_id = %s
ORDER BY version DESC
LIMIT 1
"""


class ServiceConsentRequired(Exception):
    """The household has not agreed to service use."""


class HouseholdConsentNotFound(Exception):
    """The household is missing or the caller is not an active member."""


class HouseholdConsentForbidden(Exception):
    """Only active parents can change household consents."""


class HouseholdConsentVersionConflict(Exception):
    """The current consent version differs from the request's expected version."""


@dataclass(frozen=True)
class ConsentChoices:
    service_use: bool = False
    allergy_sensitive_data: bool = False
    product_improvement: bool = False
    partner_display: bool = False


@dataclass(frozen=True)
class ConsentState:
    version: int
    choices: ConsentChoices
    policy_version: str | None = None


def _state_from_row(row: tuple | None) -> ConsentState:
    if row is None or row[0] is None:
        return ConsentState(0, ConsentChoices())
    version, service_use, allergy_sensitive_data, product_improvement, partner_display, policy = row
    return ConsentState(
        version,
        ConsentChoices(
            service_use=bool(service_use),
            allergy_sensitive_data=bool(allergy_sensitive_data),
            product_improvement=bool(product_improvement),
            partner_display=bool(partner_display),
        ),
        policy_version=policy,
    )


def read_household_consents(
    connection: Connection, *, household_id: str, user_id: str
) -> ConsentState:
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            """
            SELECT c.version, c.service_use, c.allergy_sensitive_data,
                   c.product_improvement, c.partner_display, c.policy_version
            FROM household_membership AS m
            LEFT JOIN household_consent_history AS c
                ON c.household_id = m.household_id
                AND c.version = (
                    SELECT MAX(h.version) FROM household_consent_history AS h
                    WHERE h.household_id = m.household_id
                )
            WHERE m.household_id = %s AND m.user_id = %s AND m.revoked_at IS NULL
            """,
            (household_id, user_id),
        )
        row = cursor.fetchone()
    if row is None:
        raise HouseholdConsentNotFound
    return _state_from_row(row)


def read_current_consent(cursor, household_id: str) -> ConsentState:
    cursor.execute(_LATEST_CONSENT, (household_id,))
    return _state_from_row(cursor.fetchone())


def require_service_consent(cursor, household_id: str, *, lock: bool = False) -> None:
    """Check consent, optionally serializing with updates in the caller's transaction."""
    if lock:
        cursor.execute("SELECT id FROM household WHERE id = %s FOR SHARE", (household_id,))
        if cursor.fetchone() is None:
            raise ServiceConsentRequired
    if not read_current_consent(cursor, household_id).choices.service_use:
        raise ServiceConsentRequired


def update_household_consents(
    connection: Connection,
    *,
    household_id: str,
    user_id: str,
    expected_version: int,
    choices: ConsentChoices,
    policy_version: str,
) -> ConsentState:
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                """
                SELECT role FROM household_membership
                WHERE household_id = %s AND user_id = %s AND revoked_at IS NULL
                FOR UPDATE
                """,
                (household_id, user_id),
            )
            membership = cursor.fetchone()
            if membership is None:
                raise HouseholdConsentNotFound
            if membership[0] != "parent":
                raise HouseholdConsentForbidden

            # The household exists even before its first consent revision.
            cursor.execute("SELECT id FROM household WHERE id = %s FOR UPDATE", (household_id,))
            cursor.fetchone()
            current = read_current_consent(cursor, household_id)
            if current.version != expected_version:
                raise HouseholdConsentVersionConflict

            if current.choices != choices or current.policy_version != policy_version:
                if current.choices.allergy_sensitive_data and not choices.allergy_sensitive_data:
                    cursor.execute(
                        """
                        UPDATE household_profile SET allergies = NULL, version = version + 1
                        WHERE household_id = %s AND allergies IS NOT NULL
                        """,
                        (household_id,),
                    )
                current = ConsentState(current.version + 1, choices, policy_version)
                cursor.execute(
                    """
                    INSERT INTO household_consent_history (
                        household_id, version, service_use, allergy_sensitive_data,
                        product_improvement, partner_display, policy_version, changed_by, changed_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, UTC_TIMESTAMP(6))
                    """,
                    (
                        household_id,
                        current.version,
                        choices.service_use,
                        choices.allergy_sensitive_data,
                        choices.product_improvement,
                        choices.partner_display,
                        policy_version,
                        user_id,
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return current
