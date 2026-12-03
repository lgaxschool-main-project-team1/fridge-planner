from datetime import datetime
from unittest.mock import Mock

import pytest

from app.graphs.recovery import RunningJob
from app.jobs import recover_running
from app.jobs.recover_running import RecoveryClaim, RecoveryRefused, verify_inactive


@pytest.fixture
def claim():
    return RecoveryClaim(
        RunningJob("job", "dinner_plan", "running", 4, {}, 2, "choose_menu", {}),
        "celery@worker",
        "task-123",
        datetime(2026, 12, 3),
    )


@pytest.mark.parametrize(
    "active",
    [
        None,
        {},
        {"celery@worker": [{"id": "task-123"}]},
        {"celery@other": [{"id": "task-123"}]},
        {"celery@worker": [{"invalid": True}]},
    ],
)
def test_inactive_check_fails_without_valid_absence(claim, active):
    with pytest.raises(RecoveryRefused):
        verify_inactive(claim, "task-123", Mock(**{"active.return_value": active}))


def test_inactive_check_requires_exact_operator_confirmation(claim):
    inspector = Mock(**{"active.return_value": {"celery@worker": []}})
    with pytest.raises(RecoveryRefused):
        verify_inactive(claim, "other-task", inspector)
    inspector.active.assert_not_called()
    verify_inactive(claim, "task-123", inspector)


def test_inactive_check_allows_another_worker_response_after_operator_confirmation(claim):
    inspector = Mock(**{"active.return_value": {"celery@other": []}})
    verify_inactive(claim, "task-123", inspector)


def test_fail_flag_rejects_a_recoverable_claim(claim, monkeypatch):
    decision = Mock(return_value={"action": "resuming", "reason": "pending_matches"})
    monkeypatch.setattr(recover_running, "recovery_point", decision)
    connection, checkpointer = Mock(), object()

    with pytest.raises(RecoveryRefused, match="manual"):
        recover_running.recover_claim(connection, claim, checkpointer=checkpointer, fail=True)

    decision.assert_called_once_with(claim.job, checkpointer=checkpointer)
    connection.cursor.assert_not_called()
    connection.commit.assert_not_called()


def test_manual_claim_without_fail_does_not_update_the_ledger(claim, monkeypatch):
    point = {"action": "manual", "reason": "checkpoint_advanced"}
    monkeypatch.setattr(recover_running, "recovery_point", Mock(return_value=point))
    connection = Mock()

    assert recover_running.recover_claim(connection, claim, checkpointer=object()) == {
        **point,
        "updated": False,
    }
    connection.cursor.assert_not_called()
    connection.commit.assert_not_called()


@pytest.mark.parametrize("rowcount", [1, 0])
def test_resume_update_preserves_accepted_answer_and_reports_a_lost_claim(
    claim, monkeypatch, rowcount
):
    point = {"action": "resuming", "reason": "pending_matches"}
    monkeypatch.setattr(recover_running, "recovery_point", Mock(return_value=point))
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.rowcount = rowcount

    assert recover_running.recover_claim(connection, claim, checkpointer=object()) == {
        **point,
        "target": "resuming",
        "updated": rowcount == 1,
    }
    query, params = cursor.execute.call_args.args
    assert "WHERE id = %s AND status = 'running' AND version = %s" in query
    assert "AND claimed_by = %s AND claimed_task_id = %s AND claimed_at = %s" in query
    for field, clear in zip(
        (
            "pending_type",
            "pending_payload",
            "accepted_input",
            "accepted_version",
            "accepted_by",
            "accepted_at",
        ),
        params[3:9],
        strict=True,
    ):
        assert f"{field} = IF(%s, NULL, {field})" in query
        assert clear is False
    assert params[:3] == ("resuming", False, None)
    assert params[9:] == ("job", 4, claim.hostname, claim.task_id, claim.claimed_at)
    connection.commit.assert_called_once_with()
