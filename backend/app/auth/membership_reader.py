from contextlib import closing
from dataclasses import dataclass
from typing import Literal, cast

from pymysql.connections import Connection

HouseholdRole = Literal["parent", "member"]

_SELECT_MEMBERSHIPS = """
SELECT u.id, m.household_id, m.role
FROM app_user AS u
LEFT JOIN household_membership AS m
    ON m.user_id = u.id AND m.revoked_at IS NULL
"""

_SELECT_BY_IDENTITY = (
    _SELECT_MEMBERSHIPS
    + """
WHERE u.id = (
    SELECT user_id FROM auth_identity WHERE issuer = %s AND subject = %s
)
ORDER BY m.household_id
"""
)

_SELECT_BY_USER_ID = (
    _SELECT_MEMBERSHIPS
    + """
WHERE u.id = %s
ORDER BY m.household_id
"""
)


@dataclass(frozen=True)
class HouseholdMembership:
    household_id: str
    role: HouseholdRole


@dataclass(frozen=True)
class UserMemberships:
    user_id: str
    households: tuple[HouseholdMembership, ...]


def _read_memberships(
    connection: Connection, query: str, params: tuple[str, ...]
) -> UserMemberships | None:
    with closing(connection.cursor()) as cursor:
        cursor.execute(query, params)
        rows = cursor.fetchall()

    if not rows:
        return None

    memberships = []
    for _, household_id, role in rows:
        if household_id is None:
            continue
        if role not in ("parent", "member"):
            raise ValueError("Unsupported household role")
        memberships.append(HouseholdMembership(household_id, cast(HouseholdRole, role)))

    return UserMemberships(user_id=rows[0][0], households=tuple(memberships))


def read_user_memberships(
    connection: Connection, issuer: str, subject: str
) -> UserMemberships | None:
    """Look up an already verified external identity."""
    return _read_memberships(connection, _SELECT_BY_IDENTITY, (issuer, subject))


def read_memberships_by_user_id(connection: Connection, user_id: str) -> UserMemberships | None:
    """Look up current memberships for a verified OneEat user ID."""
    return _read_memberships(connection, _SELECT_BY_USER_ID, (user_id,))
