"""도전 채소를 시작한 날(KST)에는 잘못 고른 채소를 바로잡을 수 있다(R5 승인 2026-12-14)."""

from datetime import date
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.db.households import challenge as store

TODAY = date(2026, 12, 14)


class _Tools:
    def __init__(self, status="keep"):
        self.status = status

    def check_challenge_vegetable(self, conditions, vegetable):
        return {"status": "ok"}


def _save(monkeypatch, current, vegetable, status="keep"):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [("parent",), (1,)]
    connection = MagicMock()
    connection.cursor.return_value = cursor
    monkeypatch.setattr(store, "claim_request_key", lambda c, scope, digest: (digest, None))
    monkeypatch.setattr(store, "save_request_result", lambda *a: None)
    monkeypatch.setattr(store, "read_challenge", lambda c, hid: current)
    monkeypatch.setattr(store, "read_profile_menu_conditions", lambda *a, **k: {})
    monkeypatch.setattr(
        store, "challenge_status", lambda tools, conditions, cur, today: {"status": status}
    )
    return store.save_challenge(
        connection,
        household_id=str(uuid4()),
        user_id=str(uuid4()),
        request_key=uuid4(),
        expected_version=current["version"] if current else 0,
        vegetable=vegetable,
        today=TODAY,
        tools=_Tools(),
    )


def _current(start, previous=()):
    return {
        "vegetable": "브로콜리",
        "start_date": start.isoformat(),
        "previous_vegetables": list(previous),
        "version": 3,
    }


def test_same_day_correction_replaces_without_recording_mistake(monkeypatch):
    saved = _save(monkeypatch, _current(TODAY, ["시금치"]), "당근")
    assert saved["vegetable"] == "당근"
    assert saved["start_date"] == "2026-12-14"
    assert saved["previous_vegetables"] == ["시금치"]
    assert saved["version"] == 4


def test_next_day_still_follows_two_week_rule(monkeypatch):
    with pytest.raises(store.ChallengeUnavailable):
        _save(monkeypatch, _current(date(2026, 12, 13)), "당근")


def test_same_vegetable_is_rejected_even_on_start_day(monkeypatch):
    with pytest.raises(store.ChallengeUnavailable):
        _save(monkeypatch, _current(TODAY), "브로콜리")


def test_current_invalid_replacement_keeps_history(monkeypatch):
    saved = _save(monkeypatch, _current(date(2026, 12, 10)), "당근", status="current_invalid")
    assert saved["previous_vegetables"] == ["브로콜리"]
