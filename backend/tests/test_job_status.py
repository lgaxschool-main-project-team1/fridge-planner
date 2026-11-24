import pytest

from app.graphs.runner import InMemoryJobLedger, JobRecord
from app.job_status import get_household_job_summary, to_api_status


@pytest.mark.parametrize(
    ("ledger_status", "api_status"),
    [
        ("queued", "queued"),
        ("running", "running"),
        ("resuming", "running"),
        ("waiting", "needs_input"),
        ("done", "completed"),
        ("failed", "failed"),
        ("expired", "expired"),
    ],
)
def test_ledger_status_maps_to_api_status(ledger_status, api_status):
    assert to_api_status(ledger_status) == api_status


@pytest.fixture
def ledger():
    ledger = InMemoryJobLedger()
    ledger.create_if_absent(
        JobRecord(
            job_id="job-1",
            household_id="home-1",
            graph="dinner_plan",
            status="done",
            version=3,
            result_status="held",
        )
    )
    return ledger


def test_same_household_can_read_job_summary(ledger):
    assert get_household_job_summary(ledger, "job-1", "home-1") == {
        "job_id": "job-1",
        "graph": "dinner_plan",
        "status": "completed",
        "version": 3,
        "result_status": "held",
    }


@pytest.mark.parametrize(
    ("job_id", "household_id"),
    [("job-1", "home-2"), ("missing", "home-1")],
)
def test_job_summary_is_hidden_when_unavailable(ledger, job_id, household_id):
    assert get_household_job_summary(ledger, job_id, household_id) is None
