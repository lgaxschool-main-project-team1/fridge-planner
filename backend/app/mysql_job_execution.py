from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Literal

from pymysql.connections import Connection

from .mysql_job_outcome import save_job_outcome
from .mysql_worker_job import ClaimedJob, take_queued_job
from .mysql_worker_resume import take_resuming_job


def run_pending_job(
    job_id: str,
    *,
    open_connection: Callable[[], AbstractContextManager[Connection]],
    invoke_graph: Callable[[ClaimedJob, dict[str, Any] | None], dict[str, Any]],
) -> Literal["skipped", "saved", "stale"]:
    """Claim one job, invoke its graph, and persist the outcome."""
    with open_connection() as connection:
        resumed = take_resuming_job(connection, job_id)
        job = resumed.job if resumed else take_queued_job(connection, job_id)
        if job is None:
            return "skipped"
        response = resumed.response if resumed else None
        connection.commit()

    try:
        output = invoke_graph(job, response)
        stage = output.get("stage")
        interrupts = output.get("__interrupt__") or ()
        if interrupts:
            if len(interrupts) != 1:
                raise ValueError("Expected one pending confirmation")
            pending = interrupts[0].value
            pending_type = pending["kind"]
            pending_payload = {key: value for key, value in pending.items() if key != "kind"}
            outcome = {
                "status": "waiting",
                "stage": stage,
                "pending_type": pending_type,
                "pending_payload": pending_payload,
            }
        else:
            result = output["result"]
            outcome = {
                "status": "done",
                "stage": stage,
                "result_status": result["status"],
                "result": result,
            }
    except Exception:
        outcome = {"status": "failed", "error_code": "GRAPH_EXECUTION_FAILED"}

    with open_connection() as connection:
        saved = save_job_outcome(connection, job, **outcome)
        connection.commit()

    return "saved" if saved else "stale"
