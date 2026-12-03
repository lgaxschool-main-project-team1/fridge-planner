from datetime import datetime
from unittest.mock import Mock

import pytest

from app.graphs.recovery import RunningJob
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
