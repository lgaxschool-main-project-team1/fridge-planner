from contextlib import contextmanager
from datetime import datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from pymysql.err import OperationalError

from app.db import school_meals

SOURCE = "neis:TEST:SCHOOL"
ROW = {
    "source_id": SOURCE,
    "date": "2026-12-01",
    "meal": "lunch",
    "confirmed": True,
    "items": [{"menu": "현미밥", "allergy_numbers": None}],
}


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [None],
        [{**ROW, "confirmed": False}],
        [{**ROW, "source_id": "neis:TEST:OTHER"}],
        [{key: value for key, value in ROW.items() if key != "items"}],
        [{key: value for key, value in ROW.items() if key != "date"}],
        [{**ROW, "meal": []}],
        [{**ROW, "items": [None]}],
        [{**ROW, "items": [{"allergy_numbers": None}]}],
        [{**ROW, "items": [{"menu": "현미밥"}]}],
        [{**ROW, "items": [{"menu": "현미밥", "allergy_numbers": [20]}]}],
        [{**ROW, "items": []}],
        [ROW, ROW],
    ],
)
def test_save_rejects_invalid_rows_before_accessing_mysql(monkeypatch, rows):
    connect = Mock()
    monkeypatch.setattr(school_meals, "open_mysql", connect)

    with pytest.raises(ValueError):
        school_meals.save_school_meals(SOURCE, rows, str(uuid4()))

    connect.assert_not_called()


@pytest.mark.parametrize("code", [1205, 1213, 2006, 2013])
def test_save_retries_transient_mysql_errors(monkeypatch, code):
    save = Mock(side_effect=[OperationalError(code), OperationalError(code), 1])
    sleep = Mock()
    monkeypatch.setattr(school_meals, "_save_school_meals_once", save)
    monkeypatch.setattr(school_meals.time, "sleep", sleep)
    job_id = str(uuid4())

    assert school_meals.save_school_meals(SOURCE, [ROW], job_id) == 1

    assert save.call_count == 3
    assert save.call_args.args[2] == job_id
    assert all(call == save.call_args for call in save.call_args_list)
    assert [call.args for call in sleep.call_args_list] == [(0.2,), (0.4,)]


@pytest.mark.parametrize(("code", "attempts"), [(1146, 1), (1213, 3)])
def test_save_propagates_non_retryable_or_persistent_error(monkeypatch, code, attempts):
    failure = OperationalError(code)
    save = Mock(side_effect=failure)
    monkeypatch.setattr(school_meals, "_save_school_meals_once", save)
    monkeypatch.setattr(school_meals.time, "sleep", Mock())

    with pytest.raises(OperationalError) as caught:
        school_meals.save_school_meals(SOURCE, [ROW], str(uuid4()))

    assert caught.value is failure
    assert save.call_count == attempts


def test_commit_ack_loss_reads_receipt_without_writing_again(monkeypatch):
    @contextmanager
    def connect():
        yield next(connections)

    first, second = Mock(), Mock()
    connections = iter([first, second])
    first_cursor = first.cursor.return_value
    second_cursor = second.cursor.return_value
    job = ("test-household", datetime(2026, 12, 7))
    first_cursor.fetchone.side_effect = [job, None, (1,)]

    def committed_but_disconnected():
        receipt_parameters = first_cursor.execute.call_args.args[1]
        second_cursor.fetchone.side_effect = [job, receipt_parameters[1:]]
        raise OperationalError(2013)

    first.commit.side_effect = committed_but_disconnected
    first.rollback.side_effect = OperationalError(2006)
    monkeypatch.setattr(school_meals, "open_mysql", connect)
    monkeypatch.setattr(school_meals.time, "sleep", Mock())

    assert school_meals.save_school_meals(SOURCE, [ROW], str(uuid4())) == 1

    first_cursor.executemany.assert_called_once()
    second_cursor.executemany.assert_not_called()
    assert second_cursor.execute.call_count == 2
    second.commit.assert_called_once()


def test_unreadable_cleanup_retries_transient_mysql_error(monkeypatch):
    enqueue = Mock(side_effect=[OperationalError(2013), None])
    sleep = Mock()
    monkeypatch.setattr(school_meals, "_enqueue_schedule_photo_cleanup_once", enqueue)
    monkeypatch.setattr(school_meals.time, "sleep", sleep)
    job, household, image = [str(uuid4()) for _ in range(3)]

    school_meals.enqueue_schedule_photo_cleanup(job, household, [image])

    assert enqueue.call_count == 2
    enqueue.assert_called_with(job, household, [image])
    sleep.assert_called_once_with(0.2)
