from typing import Any

from app.graphs.runner import InMemoryJobLedger, JobRecord

# Ledger format is owned by R2 (docs/contracts/state.md), API format by R6
# (docs/08_API명세.md). This module is the only place that converts between them.
JobSummary = dict[str, Any]

_STATUS_BY_LEDGER_STATE = {
    "queued": "queued",
    "running": "running",
    "resuming": "running",
    "waiting": "needs_input",
    "done": "completed",
    "failed": "failed",
    "expired": "expired",
}


def to_api_status(ledger_status: str) -> str:
    return _STATUS_BY_LEDGER_STATE[ledger_status]


def ledger_statuses(public_status: str) -> tuple[str, ...]:
    return tuple(
        state for state, public in _STATUS_BY_LEDGER_STATE.items() if public == public_status
    )


def _public_value(value: Any, *, in_details: bool = False) -> Any:
    if isinstance(value, list):
        return [_public_value(item) for item in value]
    if isinstance(value, dict):
        return {
            key: _public_value(item, in_details=key == "details")
            for key, item in value.items()
            if key != "confirmed_by" and not (in_details and key == "issues")
        }
    return value


def public_job_snapshot(snapshot: JobSummary) -> JobSummary:
    return {
        **snapshot,
        "pending_input": _public_value(snapshot["pending_input"]),
        "result": _public_value(snapshot["result"]),
    }


def to_pending_input(job: JobRecord) -> dict[str, Any] | None:
    """Ledger ``pending["kind"]`` -> API ``pending_input.type``; other fields pass through.

    Only a ``waiting`` job can be answered. A ``resuming`` job still keeps its
    pending payload in the ledger (state.md section 5) but is shown as running,
    so it gets no ``pending_input``. A pending payload without a text ``kind``
    breaks the ledger contract; it cannot be answered either, so it also gets
    ``None`` instead of failing the read API.
    """
    if job.status != "waiting" or job.pending is None:
        return None
    pending = dict(job.pending)
    kind = pending.pop("kind", None)
    if not isinstance(kind, str) or not kind:
        return None
    # ``type`` comes last so a payload field can never overwrite it.
    return {**pending, "type": kind}


def job_to_api_summary(job: JobRecord) -> JobSummary:
    return public_job_snapshot(
        {
            "job_id": job.job_id,
            "graph": job.graph,
            "status": to_api_status(job.status),
            "version": job.version,
            "pending_input": to_pending_input(job),
            "result_status": job.result_status,
            "result": job.result,
        }
    )


def get_household_job_summary(
    ledger: InMemoryJobLedger,
    job_id: str,
    authorized_household_id: str,
) -> JobSummary | None:
    job = ledger.get(job_id)
    if job is None or job.household_id != authorized_household_id:
        return None
    return job_to_api_summary(job)
