"""CI-only: run one job through MySQL with the Worker's runtime account.

Piped into the Worker container (``python - < this file``) against the
disposable CI database. It writes rows, so never run it against a real server.
Covers: idempotent creation, claim, a real LangGraph interrupt saved by the
MySQL checkpointer, accepting a parent response, resume to done, and no rerun.
"""

from contextlib import closing
from datetime import UTC, datetime
from typing import TypedDict
from uuid import uuid4

from app.db.checkpointer import open_mysql_checkpointer
from app.db.connection import open_mysql
from app.jobs.accept_response import accept_job_response
from app.jobs.creation import create_job_once
from app.jobs.execution import run_pending_job
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class State(TypedDict, total=False):
    job_id: str
    household_id: str
    graph: str
    meal_date: str
    stage: str
    result: dict


def ask(state: State) -> dict:
    answer = interrupt({"kind": "confirm_meal", "meal_date": state["meal_date"]})
    return {
        "stage": "ask",
        "result": {
            "status": "approved",
            "menu": {"name": "CI 메뉴"},
            "ate": answer["ate"],
            "role": answer["confirmed_by"]["role"],
        },
    }


builder = StateGraph(State)
builder.add_node("ask", ask)
builder.add_edge(START, "ask")
builder.add_edge("ask", END)


def invoke(job, response):
    with open_mysql_checkpointer() as saver:
        graph = builder.compile(checkpointer=saver)
        config = {"configurable": {"thread_id": job.job_id}}
        if response is not None:
            return graph.invoke(Command(resume=response), config)
        start = {
            **job.request_payload,
            "job_id": job.job_id,
            "household_id": job.household_id,
            "graph": job.graph,
        }
        return graph.invoke(start, config)


def row(job_id):
    with open_mysql() as connection, closing(connection.cursor()) as cursor:
        cursor.execute(
            "SELECT status, version, pending_type, result_status FROM agent_job WHERE id = %s",
            (job_id,),
        )
        return cursor.fetchone()


key = uuid4()
request = {
    "household_id": "ci-household",
    "created_by": "ci-parent",
    "request_path": "/ci/dinner-plans",
    "idempotency_key": key,
    "graph": "dinner_plan",
    "request_payload": {"meal_date": "2026-11-27"},
}
with open_mysql() as connection:
    job_id, created = create_job_once(connection, **request)
    assert created is True
with open_mysql() as connection:
    assert create_job_once(connection, **request) == (job_id, False), (
        "replay must return the same job"
    )

assert (
    run_pending_job(job_id, open_connection=open_mysql, invoke_graph=invoke) == "saved"
)
status, version, pending_type, _ = row(job_id)
assert (status, pending_type) == ("waiting", "confirm_meal"), (status, pending_type)

with open_mysql() as connection:
    accepted = accept_job_response(
        connection,
        job_id=job_id,
        household_id="ci-household",
        pending_type="confirm_meal",
        expected_version=version,
        response_data={"ate": True},
        actor_id="ci-parent",
        actor_role="parent",
        request_time=datetime.now(UTC),
    )
assert accepted, "waiting job must accept the response once"

assert (
    run_pending_job(job_id, open_connection=open_mysql, invoke_graph=invoke) == "saved"
)
status, _, _, result_status = row(job_id)
assert (status, result_status) == ("done", "approved"), (status, result_status)
assert (
    run_pending_job(job_id, open_connection=open_mysql, invoke_graph=invoke)
    == "skipped"
)

print("MySQL job smoke passed: create, wait, resume and finish via runtime account.")
