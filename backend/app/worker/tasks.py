"""Run queued and resuming dinner jobs using the local MySQL integration."""

from collections.abc import Callable
from contextlib import closing
from typing import Any
from uuid import UUID

from celery import Celery
from langgraph.types import Command

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql
from app.db.households.consents import require_service_consent
from app.graphs.registry import build_graph
from app.jobs.execution import run_pending_job
from app.jobs.worker_claim import ClaimedJob
from app.jobs.writer import WorkerClaim
from app.worker.config import JOB_TASK


def register_job_task(
    app: Celery,
    *,
    tools_for_job: Callable[[ClaimedJob], Any],
) -> None:
    def invoke_graph(job: ClaimedJob, response: dict[str, Any] | None) -> dict[str, Any]:
        if job.graph == "dinner_plan":
            with open_mysql() as connection, closing(connection.cursor()) as cursor:
                require_service_consent(cursor, job.household_id)
        with open_mysql_checkpointer() as saver:
            # R2 registry: the stored graph name picks the builder (unknown -> ValueError).
            graph = build_graph(job.graph, tools_for_job(job), checkpointer=saver)
            config = {"configurable": {"thread_id": job.job_id}}
            # Request fields (meal_date, adult lunch/goal) first; server-owned IDs win.
            graph_input = {
                **job.request_payload,
                "job_id": job.job_id,
                "household_id": job.household_id,
                "graph": job.graph,
            }
            if response is None:
                return graph.invoke(graph_input, config)
            if job.graph == "meal_record" and job.pending_type == "confirm_meal":
                # The ledger creates B1 atomically with A. Initialize the graph's
                # checkpoint when the first committed B1 response reaches the Worker.
                if not graph.get_state(config).values:
                    graph.invoke(graph_input, config)
            return graph.invoke(Command(resume=response), config)

    # shared=False: register on this app only. Celery's default shares the task
    # globally, so a later app would silently keep the first callable.
    @app.task(name=JOB_TASK, shared=False, bind=True)
    def run_job(task, job_id: str) -> str:
        try:
            parsed_id = UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            return "skipped"
        if parsed_id.version != 4 or str(parsed_id) != job_id:
            return "skipped"
        request = task.request
        claim = (
            WorkerClaim(request.hostname, request.id) if request.hostname and request.id else None
        )
        return run_pending_job(
            job_id, open_connection=open_mysql, invoke_graph=invoke_graph, claim=claim
        )
