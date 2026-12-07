"""Verify the share card counts distinct taste days of current children in MySQL."""

import json
from contextlib import closing
from datetime import date
from uuid import UUID, uuid4

from fastapi import Response

from app.api.auth import AuthenticatedUser, HouseholdMembership
from app.api.households.challenge import _settings, prepare_share_card
from app.db.connection import open_mysql

household, parent, first, second, removed = (str(uuid4()) for _ in range(5))
current = {"vegetable": "브로콜리", "start_date": "2026-10-01", "version": 1, "previous_vegetables": []}
profile = {"members": [{"member_id": child, "kind": "child"} for child in (first, second)]}
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO household (id, display_name) VALUES (%s, 'CI 공유')", (household,))
    cursor.execute(
        "INSERT INTO household_profile (household_id, version, profile) VALUES (%s, 1, %s)",
        (household, json.dumps(profile)),
    )
    cursor.execute(
        "INSERT INTO household_challenge VALUES (%s, %s, %s, JSON_ARRAY(), 1, UTC_TIMESTAMP(6))",
        (household, current["vegetable"], date(2026, 10, 1)),
    )
    rows = [
        (first, 1, "confirmed", True, "브로콜리"),
        (second, 1, "confirmed", True, "브로콜리"),
        (first, 2, "confirmed", True, "브로콜리"),
        (removed, 3, "confirmed", True, "브로콜리"),
        (second, 4, "confirmed", "true", "브로콜리"),
        (second, 5, "unconfirmed", True, "브로콜리"),
        (second, 6, "confirmed", True, "당근"),
    ]
    cursor.executemany(
        "INSERT INTO meal_record (household_id, child_id, meal_date, revision, record) "
        "VALUES (%s, %s, %s, 1, %s)",
        [
            (household, child, date(2026, 10, day),
             json.dumps({"status": status, "tasted_knowingly": tasted, "vegetable": vegetable}))
            for child, day, status, tasted, vegetable in rows
        ],
    )

hid = UUID(household)
user = AuthenticatedUser(parent, frozenset({household}), (HouseholdMembership(household, "parent"),))
response = Response()
card = prepare_share_card(hid, _settings(hid, current).challenge_id, response, user)
assert card.tasted_days == 2
assert response.headers["Cache-Control"] == "no-store"
print("MySQL challenge share: distinct taste days, current children and JSON booleans verified.")
