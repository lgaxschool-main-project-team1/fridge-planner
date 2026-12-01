from contextlib import nullcontext
from datetime import date
from unittest.mock import Mock

import pytest

from app.tools import school_meal_fallback as fallback

SOURCE = "neis:B10:1234567"
DAY = "2026-12-01"
HOUSEHOLD = "test-household"


@pytest.mark.parametrize("rows", [[], [{"meal": "lunch"}]])
def test_live_success_does_not_open_mysql(monkeypatch, rows):
    live = {"status": "ok", "rows": rows}
    monkeypatch.setattr(fallback, "fetch_neis_meals", Mock(return_value=live))
    connect = Mock()
    monkeypatch.setattr(fallback, "open_mysql", connect)

    assert fallback.fetch_neis_meals_with_fallback(SOURCE, DAY, DAY, household_id=HOUSEHOLD) == live
    connect.assert_not_called()


@pytest.mark.parametrize("has_stored_row", [True, False])
def test_live_failure_uses_only_scoped_confirmed_lunch(monkeypatch, has_stored_row):
    stored = (
        [
            {
                "source_id": SOURCE,
                "date": DAY,
                "meal": "lunch",
                "confirmed": True,
                "confirmed_empty": True,
                "items": [],
            }
        ]
        if has_stored_row
        else []
    )
    live = {"status": "unavailable", "rows": []}
    monkeypatch.setattr(fallback, "fetch_neis_meals", Mock(return_value=live))
    connection = object()
    monkeypatch.setattr(fallback, "open_mysql", lambda: nullcontext(connection))
    reader = Mock(return_value=stored)
    monkeypatch.setattr(fallback, "read_confirmed_school_meals", reader)

    result = fallback.fetch_neis_meals_with_fallback(SOURCE, DAY, DAY, household_id=HOUSEHOLD)

    reader.assert_called_once_with(
        connection,
        household_id=HOUSEHOLD,
        source_id=SOURCE,
        start=date(2026, 12, 1),
        end=date(2026, 12, 1),
        meal="lunch",
    )
    assert result == ({"status": "cached", "rows": stored} if has_stored_row else live)
