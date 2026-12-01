from unittest.mock import Mock
from uuid import uuid4

import pytest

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
