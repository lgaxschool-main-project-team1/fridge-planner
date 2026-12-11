import json
import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Literal

from pymysql.connections import Connection

from app.db.households.consents import ServiceConsentRequired
from app.jobs.dinner_approval import save_dinner_approval
from app.jobs.outcome import fail_unreadable_job, save_job_outcome, service_consent_hold
from app.jobs.worker_claim import ClaimedJob, take_queued_job
from app.jobs.worker_resume import take_resuming_job
from app.jobs.writer import WorkerClaim

logger = logging.getLogger(__name__)

GRAPH_EXECUTION_FAILED = "GRAPH_EXECUTION_FAILED"
INVALID_STORED_JOB = "INVALID_STORED_JOB"


def _build_outcome(output: dict[str, Any]) -> dict[str, Any]:
    stage = output.get("stage")
    interrupts = output.get("__interrupt__") or ()
    if interrupts:
        if len(interrupts) != 1:
            raise ValueError("Expected one pending confirmation")
        pending = interrupts[0].value
        outcome = {
            "status": "waiting",
            "stage": stage,
            "pending_type": pending["kind"],
            "pending_payload": {key: value for key, value in pending.items() if key != "kind"},
        }
    else:
        result = output["result"]
        outcome = {
            "status": "done",
            "stage": stage,
            "result_status": result["status"],
            "result": result,
        }
    # Fail here, inside the graph's error handling, rather than at save time:
    # a value MySQL JSON cannot store must not leave the job stuck in running.
    json.dumps(
        [outcome.get("pending_payload"), outcome.get("result")],
        allow_nan=False,
    )
    return outcome


def run_pending_job(
    job_id: str,
    *,
    open_connection: Callable[[], AbstractContextManager[Connection]],
    claim: WorkerClaim | None = None,
    invoke_graph: Callable[[ClaimedJob, dict[str, Any] | None], dict[str, Any]],
) -> Literal["skipped", "saved", "stale", "failed"]:
    """Claim one job, invoke its graph, and persist the outcome."""
    with open_connection() as connection:
        try:
            resumed = take_resuming_job(connection, job_id, claim=claim)
            job = resumed.job if resumed else take_queued_job(connection, job_id, claim=claim)
        except ValueError:
            # Broken stored input never gets better on retry.
            logger.exception("job %s has unreadable stored input", job_id)
            failed = fail_unreadable_job(connection, job_id, INVALID_STORED_JOB)
            connection.commit()
            return "failed" if failed else "skipped"
        if job is None:
            return "skipped"
        response = resumed.response if resumed else None
        connection.commit()

    try:
        outcome = _build_outcome(invoke_graph(job, response))
    except ServiceConsentRequired:
        outcome = service_consent_hold()
    except Exception:
        logger.exception("graph execution failed for job %s", job_id)
        outcome = {"status": "failed", "error_code": GRAPH_EXECUTION_FAILED}

    with open_connection() as connection:
        if job.graph == "dinner_plan" and outcome.get("result_status") in {
            "approved",
            "substitute",
        }:
            connection.begin()
            try:
                saved = save_dinner_approval(connection, job, outcome)
                if not saved:
                    connection.rollback()
                    return "stale"
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        else:
            saved = save_job_outcome(connection, job, **outcome)
            connection.commit()

    return "saved" if saved else "stale"
