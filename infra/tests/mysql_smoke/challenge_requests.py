"""Submit duplicate names after the real R3 custom-vegetable checks."""

import json
from contextlib import closing
from uuid import uuid4

from app.db.connection import open_mysql
from app.db.households.challenge_requests import (
    VegetableNotAccepted,
    list_requests,
    request_vegetable_review,
)
from app.db.households.household import create_household_once
from app.planning.catalog import load_catalog
from app.planning.menu_tools import R3MenuTools

actor, child = str(uuid4()), str(uuid4())
with open_mysql() as connection, closing(connection.cursor()) as cursor:
    cursor.execute("INSERT INTO app_user (id) VALUES (%s)", (actor,))
    household = create_household_once(
        connection, user_id=actor, display_name="CI 도전", request_key=uuid4()
    )
    cursor.execute(
        "INSERT INTO household_profile (household_id, version, profile, allergies) "
        "VALUES (%s, 1, %s, %s)",
        (
            household,
            json.dumps({"members": [{"member_id": child, "kind": "child"}]}),
            json.dumps([{"member_id": child, "status": "absent", "ingredients": []}]),
        ),
    )
    cursor.execute(
        "INSERT INTO household_consent_history (household_id, version, service_use, allergy_sensitive_data, "
        "product_improvement, partner_display, changed_by, changed_at, policy_version) "
        "VALUES (%s, 1, 1, 1, 0, 0, %s, UTC_TIMESTAMP(6), 'ci')",
        (household, actor),
    )
    settings = dict(household_id=household, user_id=actor, tools=R3MenuTools(load_catalog()))
    created = request_vegetable_review(connection, raw_name=" 보라별잎 ", **settings)
    assert request_vegetable_review(connection, raw_name="보라별잎", **settings) == created
    assert created["status"] == "pending_review"
    assert list_requests(connection, household) == [created]
    assert list_requests(connection, str(uuid4())) == []
    try:
        request_vegetable_review(connection, raw_name="둘째!", **settings)
    except VegetableNotAccepted:
        pass
    else:
        raise AssertionError("Invalid vegetable names must not be stored")
    cursor.execute(
        "SELECT raw_name FROM challenge_vegetable_request WHERE household_id=%s", (household,)
    )
    assert cursor.fetchall() == ((" 보라별잎 ",),)
    english = request_vegetable_review(connection, raw_name="Starleaf", **settings)
    assert request_vegetable_review(connection, raw_name="starleaf", **settings) == english
    assert len(list_requests(connection, household)) == 2

print("MySQL challenge review: duplicate intake reused a row and private input stayed scoped.")
