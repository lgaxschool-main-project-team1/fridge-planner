import pytest

from app.graphs.runner import InMemoryJobLedger, JobRecord
from app.jobs.status import get_household_job_summary, job_to_api_summary, to_api_status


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
        "pending_input": None,
        "result_status": "held",
        "result": None,
    }


PENDING = {"kind": "choose_alternative", "options": [{"id": "spicy"}]}


def make_job(status, pending=PENDING, result=None):
    return JobRecord("job-1", "home-1", "dinner_plan", status, 5, pending=pending, result=result)


def test_waiting_job_exposes_pending_kind_as_type():
    summary = job_to_api_summary(make_job("waiting"))
    assert summary["status"] == "needs_input"
    assert summary["pending_input"] == {
        "type": "choose_alternative",
        "options": [{"id": "spicy"}],
    }


def test_payload_field_cannot_overwrite_type():
    job = make_job("waiting", pending={"kind": "approve_plan", "type": "forged"})
    assert job_to_api_summary(job)["pending_input"] == {"type": "approve_plan"}


@pytest.mark.parametrize("pending", [{"target": "fridge"}, {"kind": None}, {"kind": ""}])
def test_pending_without_kind_is_not_answerable(pending):
    # Broken ledger payload: no pending_input instead of a 500 on read.
    summary = job_to_api_summary(make_job("waiting", pending=pending))
    assert summary["status"] == "needs_input"
    assert summary["pending_input"] is None


def test_pending_conversion_does_not_change_the_record():
    job = make_job("waiting")
    job_to_api_summary(job)
    assert job.pending == PENDING


@pytest.mark.parametrize("status", ["queued", "running", "resuming", "done", "expired", "failed"])
def test_only_waiting_job_has_pending_input(status):
    # resuming keeps pending in the ledger but cannot be answered.
    assert job_to_api_summary(make_job(status))["pending_input"] is None


def test_completed_job_returns_result():
    result = {"status": "held", "reason": "needs_confirmation"}
    summary = job_to_api_summary(make_job("done", pending=None, result=result))
    assert summary["result"] == result


@pytest.mark.parametrize(
    ("job_id", "household_id"),
    [("job-1", "home-2"), ("missing", "home-1")],
)
def test_job_summary_is_hidden_when_unavailable(ledger, job_id, household_id):
    assert get_household_job_summary(ledger, job_id, household_id) is None
