from datetime import datetime
from unittest.mock import Mock

import pytest

from app.jobs import dinner_approval
from app.jobs.worker_claim import ClaimedJob


@pytest.mark.parametrize("result_status", ["approved", "substitute"])
def test_profile_change_after_validation_holds_before_plan_insert(monkeypatch, result_status):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.side_effect = [
        ('{"role":"parent","id":"parent"}', datetime(2026, 12, 15)),
        (3,),
    ]
    consent = Mock()
    save = Mock(return_value=True)
    monkeypatch.setattr(dinner_approval, "require_service_consent", consent)
    monkeypatch.setattr(dinner_approval, "save_job_outcome", save)
    job = ClaimedJob("job", "household", "dinner_plan", 2, {"meal_date": "2026-12-15"})
    result = {
        "status": result_status,
        "accepted": True,
        "menu": {"name": "저녁"},
        "_profile_version": 2,
    }

    assert dinner_approval.save_dinner_approval(
        connection, job, {"stage": "approve_plan", "result": result}
    )

    consent.assert_called_once_with(cursor, "household", lock=True)
    assert cursor.execute.call_count == 2
    assert "SELECT version FROM household_profile" in cursor.execute.call_args.args[0]
    assert save.call_args.kwargs["result"] == {"status": "held", "reason": "validation_failed"}
