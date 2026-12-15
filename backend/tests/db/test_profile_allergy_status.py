import json
from unittest.mock import MagicMock

from app.db.households.profiles import read_profile_menu_snapshot


def snapshot(members, allergies):
    connection = MagicMock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (
        1,
        json.dumps({"members": members, "adult_goal": None}),
        json.dumps(allergies) if allergies is not None else None,
    )
    return read_profile_menu_snapshot(connection, household_id="h1")[1]


def test_unknown_answer_counts_as_none_but_unanswered_member_still_asks():
    members = [{"member_id": "a", "kind": "adult"}, {"member_id": "c", "kind": "child"}]
    answered = [
        {"member_id": "a", "status": "absent", "ingredients": []},
        {"member_id": "c", "status": "unknown", "ingredients": []},
    ]
    # "모름" adds nothing to avoid, the same as "없음" (#424).
    assert snapshot(members, answered)["allergy_status"] == "known"
    # A member with no answer, or allergy data filtered out by consent, still asks.
    assert snapshot(members, answered[:1])["allergy_status"] == "unknown"
    assert snapshot(members, None)["allergy_status"] == "unknown"
