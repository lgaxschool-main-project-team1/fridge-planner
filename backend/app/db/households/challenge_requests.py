"""Parent-submitted vegetable names wait for separate catalog review."""

from contextlib import closing
from datetime import UTC

from app.db.households.challenge import ChallengeForbidden
from app.db.households.profiles import read_profile_menu_conditions

_COLUMNS = "vegetable, review_status, ingredient_id, rejection_reason, submitted_at"


def _response(row):
    vegetable, status, ingredient_id, reason, submitted = row
    return {
        "vegetable": vegetable,
        "status": status,
        "ingredient_id": ingredient_id,
        "rejection_reason": reason,
        "submitted_at": submitted.replace(tzinfo=UTC),
    }


class VegetableNotAccepted(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__("Vegetable is not eligible for a review request")


def request_vegetable_review(connection, *, household_id, user_id, raw_name, tools):
    connection.begin()
    try:
        with closing(connection.cursor()) as cursor:
            cursor.execute(
                "SELECT role FROM household_membership WHERE household_id=%s AND user_id=%s "
                "AND revoked_at IS NULL FOR UPDATE",
                (household_id, user_id),
            )
            if cursor.fetchone() != ("parent",):
                raise ChallengeForbidden
            cursor.execute("SELECT id FROM household WHERE id=%s FOR UPDATE", (household_id,))
            cursor.fetchone()
            conditions = read_profile_menu_conditions(connection, household_id=household_id)
            checked = tools.check_custom_vegetable(conditions, raw_name)
            if checked["status"] != "pending_review":
                raise VegetableNotAccepted(checked["status"])
            vegetable = checked["vegetable"]
            cursor.execute(
                "INSERT INTO challenge_vegetable_request "
                "(household_id, vegetable, raw_name, submitted_at) "
                "VALUES (%s, %s, %s, UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE vegetable=vegetable",
                (household_id, vegetable, raw_name),
            )
            cursor.execute(
                f"SELECT {_COLUMNS} FROM challenge_vegetable_request "
                "WHERE household_id=%s AND vegetable=%s",
                (household_id, vegetable),
            )
            row = cursor.fetchone()
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return _response(row)


def list_requests(connection, household_id):
    with closing(connection.cursor()) as cursor:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM challenge_vegetable_request WHERE household_id=%s "
            "ORDER BY submitted_at DESC, vegetable LIMIT 50",
            (household_id,),
        )
        return [_response(row) for row in cursor.fetchall()]
