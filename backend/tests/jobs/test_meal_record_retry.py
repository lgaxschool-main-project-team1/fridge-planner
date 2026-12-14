from unittest.mock import Mock

import pytest
from pymysql.err import OperationalError

from app.db import meal_records


@pytest.mark.parametrize("code", [1205, 1213, 2006, 2013])
def test_transient_error_retries_same_job(monkeypatch, code):
    record = {"revision": 1}
    save = Mock(side_effect=[OperationalError(code), OperationalError(code), record])
    sleep = Mock()
    monkeypatch.setattr(meal_records, "_save_meal_record_once", save)
    monkeypatch.setattr(meal_records.time, "sleep", sleep)

    cleanup = {"rejected-photo": None}
    rejected = frozenset(cleanup)
    assert (
        meal_records.save_meal_record(
            record, "job", photo_cleanup=cleanup, rejected_photo_ids=rejected
        )
        is record
    )
    assert save.call_count == 3
    assert all(call.args == (record, "job", cleanup, rejected) for call in save.call_args_list)
    assert [call.args for call in sleep.call_args_list] == [(0.2,), (0.4,)]


@pytest.mark.parametrize(("code", "attempts"), [(1146, 1), (1213, 3)])
def test_save_failure_propagates_after_allowed_attempts(monkeypatch, code, attempts):
    error = OperationalError(code)
    save = Mock(side_effect=error)
    monkeypatch.setattr(meal_records, "_save_meal_record_once", save)
    monkeypatch.setattr(meal_records.time, "sleep", Mock())

    with pytest.raises(OperationalError) as caught:
        meal_records.save_meal_record({}, "job")

    assert caught.value is error
    assert save.call_count == attempts
