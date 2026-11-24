from .graphs.runner import InMemoryJobLedger, JobRecord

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


def job_to_api_summary(job: JobRecord) -> dict[str, str | int | None]:
    return {
        "job_id": job.job_id,
        "graph": job.graph,
        "status": to_api_status(job.status),
        "version": job.version,
        "result_status": job.result_status,
    }


def get_household_job_summary(
    ledger: InMemoryJobLedger,
    job_id: str,
    authorized_household_id: str,
) -> dict[str, str | int | None] | None:
    job = ledger.get(job_id)
    if job is None or job.household_id != authorized_household_id:
        return None
    return job_to_api_summary(job)
