import json
from unittest.mock import Mock

import pytest

from app.db.households.meal_source import (
    MealSource,
    MealSourceChildNotFound,
    MealSourceForbidden,
    MealSourceNotFound,
    MealSourceProfileInvalid,
    MealSourceVersionConflict,
    read_child_meal_source_ids,
    read_child_meal_sources,
    update_child_meal_source,
)

SOURCE = MealSource("kindergarten", "우리 유치원", "photo:우리 유치원")
CHILD = "00000000-0000-4000-8000-000000000001"
SIBLING = "00000000-0000-4000-8000-000000000002"
PROFILE = (
    json.dumps(
        {
            "members": [
                {"member_id": "adult-1", "kind": "adult"},
                {"member_id": CHILD, "kind": "child"},
                {"member_id": SIBLING, "kind": "child"},
            ]
        }
    ),
)


@pytest.fixture
def connection_and_cursor():
    connection = Mock()
    cursor = connection.cursor.return_value
    return connection, cursor


def update(connection, expected_version, child_id=CHILD):
    return update_child_meal_source(
        connection,
        household_id="test-household",
        child_id=child_id,
        user_id="test-user",
        expected_version=expected_version,
        source=SOURCE,
    )


@pytest.mark.parametrize(
    ("membership", "error"),
    [(None, MealSourceNotFound), (("member",), MealSourceForbidden)],
)
def test_non_parent_never_locks_or_writes_source(connection_and_cursor, membership, error):
    connection, cursor = connection_and_cursor
    cursor.fetchone.return_value = membership

    with pytest.raises(error):
        update(connection, 0)

    cursor.execute.assert_called_once()
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_unknown_child_is_rejected_before_reading_the_source(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [("parent",), ("test-household",), PROFILE]

    with pytest.raises(MealSourceChildNotFound):
        update(connection, 0, child_id="adult-1")

    assert cursor.execute.call_count == 3
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_first_source_is_written_for_that_child_only(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [("parent",), ("test-household",), PROFILE, None]

    assert update(connection, 0, child_id=SIBLING) == (1, SOURCE)

    sql, params = cursor.execute.call_args.args
    assert "INSERT INTO child_meal_source" in sql
    assert params == (
        "test-household",
        SIBLING,
        SOURCE.kind,
        SOURCE.institution_name,
        SOURCE.source_id,
        1,
    )
    connection.commit.assert_called_once()


def test_same_source_keeps_version_without_writing(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [
        ("parent",),
        ("test-household",),
        PROFILE,
        (3, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
    ]

    assert update(connection, 3) == (3, SOURCE)

    assert cursor.execute.call_count == 4
    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_stale_version_rejects_even_same_source(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [
        ("parent",),
        ("test-household",),
        PROFILE,
        (3, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
    ]

    with pytest.raises(MealSourceVersionConflict):
        update(connection, 2)

    assert cursor.execute.call_count == 4
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


def test_list_has_every_registered_child_in_profile_order(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.return_value = PROFILE
    cursor.fetchall.return_value = [
        (SIBLING, 2, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
        ("removed-child", 1, "daycare", "옛 어린이집", "photo:옛 어린이집"),
    ]

    assert read_child_meal_sources(connection, household_id="test-household") == [
        (CHILD, 0, None),
        (SIBLING, 2, SOURCE),
    ]


def test_source_ids_cover_only_the_requested_children(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchall.return_value = [
        (CHILD, 1, "elementary_school", "서울초등학교", "neis:B10:1"),
        (SIBLING, 2, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
    ]

    assert read_child_meal_source_ids(
        connection, household_id="test-household", child_ids=[SIBLING, "child-3"]
    ) == {SIBLING: SOURCE.source_id}
    assert read_child_meal_source_ids(connection, household_id="h", child_ids=[]) == {}


@pytest.mark.parametrize("profile", ["{}", "null", '{"members": {}}', '{"members": [null]}', "{"])
def test_invalid_profile_stops_source_update(connection_and_cursor, profile):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [("parent",), ("test-household",), (profile,)]

    with pytest.raises(MealSourceProfileInvalid):
        update(connection, 0)

    assert cursor.execute.call_count == 3
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()


@pytest.mark.parametrize("child_id", [None, 42, "", "not-a-uuid"])
def test_invalid_stored_child_id_stops_source_list(connection_and_cursor, child_id):
    connection, cursor = connection_and_cursor
    cursor.fetchone.return_value = (
        json.dumps({"members": [{"member_id": child_id, "kind": "child"}]}),
    )

    with pytest.raises(MealSourceProfileInvalid):
        read_child_meal_sources(connection, household_id="test-household")

    cursor.execute.assert_called_once()
