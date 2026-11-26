"""Run queued and resuming dinner jobs using the local MySQL integration."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from celery import Celery
from langgraph.types import Command

from .celery_config import JOB_TASK
from .graphs.dinner_plan import DinnerPlanTools, build_dinner_plan_graph
from .mysql_checkpointer import open_mysql_checkpointer
from .mysql_connection import open_local_mysql
from .mysql_job_execution import run_pending_job
from .mysql_worker_job import ClaimedJob


def register_job_task(
    app: Celery,
    *,
    tools_for_job: Callable[[ClaimedJob], DinnerPlanTools],
) -> None:
    def invoke_graph(job: ClaimedJob, response: dict[str, Any] | None) -> dict[str, Any]:
        if job.graph != "dinner_plan":
            raise ValueError("Unsupported graph")
        with open_mysql_checkpointer() as saver:
            graph = build_dinner_plan_graph(tools_for_job(job), checkpointer=saver)
            config = {"configurable": {"thread_id": job.job_id}}
            if response is not None:
                return graph.invoke(Command(resume=response), config)
            # Request fields (meal_date, adult lunch/goal) first; server-owned IDs win.
            graph_input = {
                **job.request_payload,
                "job_id": job.job_id,
                "household_id": job.household_id,
                "graph": job.graph,
            }
            return graph.invoke(graph_input, config)

    @app.task(name=JOB_TASK)
    def run_job(job_id: str) -> str:
        try:
            parsed_id = UUID(job_id)
        except (ValueError, TypeError, AttributeError):
            return "skipped"
        if parsed_id.version != 4 or str(parsed_id) != job_id:
            return "skipped"
        return run_pending_job(job_id, open_connection=open_local_mysql, invoke_graph=invoke_graph)
