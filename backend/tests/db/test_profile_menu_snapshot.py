import json
from unittest.mock import MagicMock

from app.db.households.profiles import read_profile_menu_snapshot


def snapshot(members, allergies=()):
    cursor = MagicMock()
    cursor.fetchone.return_value = (
        3,
        json.dumps({"members": members, "adult_goal": None}),
        json.dumps(list(allergies)),
    )
    connection = MagicMock()
    connection.cursor.return_value = cursor
    return read_profile_menu_snapshot(connection, household_id="h1")


def test_child_ages_reach_the_menu_conditions_for_the_guide_band():
    # #501: the child's-portion guide picks its band from these ages.
    version, conditions = snapshot(
        [
            {"member_id": "p", "kind": "adult"},
            {"member_id": "a", "kind": "child", "age": 7},
            {"member_id": "b", "kind": "child", "age": 4},
        ]
    )
    assert version == 3
    assert conditions["child_ages"] == [7, 4]
    assert conditions["servings"] == {"adults": 1, "children": 2}


def test_a_child_saved_without_an_age_is_skipped_instead_of_failing():
    _, conditions = snapshot(
        [
            {"member_id": "p", "kind": "adult", "age": None},
            {"member_id": "a", "kind": "child"},
            {"member_id": "b", "kind": "child", "age": None},
            {"member_id": "c", "kind": "child", "age": 6},
        ]
    )
    assert conditions["child_ages"] == [6]


def test_no_members_adds_no_child_ages():
    _, conditions = snapshot([])
    assert "child_ages" not in conditions
