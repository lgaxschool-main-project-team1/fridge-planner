from unittest.mock import Mock

import pytest

from app.db.households.meal_source import (
    MealSource,
    MealSourceForbidden,
    MealSourceNotFound,
    MealSourceVersionConflict,
    update_meal_source,
)

SOURCE = MealSource("kindergarten", "우리 유치원", "photo:우리 유치원")


@pytest.fixture
def connection_and_cursor():
    connection = Mock()
    cursor = connection.cursor.return_value
    return connection, cursor


def update(connection, expected_version):
    return update_meal_source(
        connection,
        household_id="test-household",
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


def test_same_source_keeps_version_without_writing(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [
        ("parent",),
        ("test-household",),
        (3, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
    ]

    assert update(connection, 3) == (3, SOURCE)

    assert cursor.execute.call_count == 3
    connection.commit.assert_called_once()
    connection.rollback.assert_not_called()


def test_stale_version_rejects_even_same_source(connection_and_cursor):
    connection, cursor = connection_and_cursor
    cursor.fetchone.side_effect = [
        ("parent",),
        ("test-household",),
        (3, SOURCE.kind, SOURCE.institution_name, SOURCE.source_id),
    ]

    with pytest.raises(MealSourceVersionConflict):
        update(connection, 2)

    assert cursor.execute.call_count == 3
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
