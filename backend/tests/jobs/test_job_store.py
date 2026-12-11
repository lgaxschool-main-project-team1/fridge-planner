"""R6 checks for job creation and execution edge cases (fake MySQL connections).

The normal waiting/done/failed/claim-lost paths of ``run_pending_job`` are
covered by R2's tests; these cover input hand-off, idempotency and the paths
that must not leave a job stuck or redispatched forever.
"""

import datetime
import json
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from celery import Celery

from app.jobs import execution as job_execution
from app.jobs.creation import IdempotencyConflict, create_job_once
from app.jobs.worker_claim import ClaimedJob
from app.worker import tasks as worker_tasks
from app.worker.config import JOB_TASK

JOB_ID = "123e4567-e89b-42d3-a456-426614174000"
KEY = UUID("6f1c2a52-3c1e-4b8e-9d0a-2b7e5f4c1a90")


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rowcount = 1

    def execute(self, sql, params):
        self.conn.executed.append((" ".join(sql.split()), params))
        self.rowcount = self.conn.rowcount

    def fetchone(self):
        return self.conn.rows.pop(0) if self.conn.rows else None

    def close(self):
        pass


class FakeConnection:
    def __init__(self, rows=(), rowcount=1):
        self.rows = list(rows)
        self.rowcount = rowcount
        self.executed = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    def begin(self):
        pass

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def opener(*connections):
    queue = list(connections)

    @contextmanager
    def open_connection():
        yield queue.pop(0)

    return open_connection


def claimed(payload=None):
    return ClaimedJob(JOB_ID, "h1", "dinner_plan", 2, payload or {"meal_date": "2026-11-27"})


# --- graph input -----------------------------------------------------------


def test_graph_start_input_includes_request_payload(monkeypatch):
    seen = {}

    class Graph:
        def invoke(self, graph_input, config):
            seen["input"], seen["config"] = graph_input, config
            return {"result": {"status": "approved"}}

    @contextmanager
    def fake_saver():
        yield object()

    monkeypatch.setattr(worker_tasks, "open_mysql", lambda: nullcontext(Mock()))
    monkeypatch.setattr(worker_tasks, "require_service_consent", Mock())
    monkeypatch.setattr(worker_tasks, "open_mysql_checkpointer", fake_saver)
    monkeypatch.setattr(worker_tasks, "build_graph", lambda name, tools, checkpointer: Graph())

    def fake_run(job_id, *, open_connection, invoke_graph, claim):
        job = claimed({"meal_date": "2026-11-27", "adult_goal": "평소대로", "job_id": "spoofed"})
        return invoke_graph(job, None)

    monkeypatch.setattr(worker_tasks, "run_pending_job", fake_run)
    app = Celery("test")
    worker_tasks.register_job_task(app, tools_for_job=lambda job: None)
    app.tasks[JOB_TASK].run(JOB_ID)

    assert seen["input"] == {
        "meal_date": "2026-11-27",
        "adult_goal": "평소대로",
        "job_id": JOB_ID,  # server-owned value wins over the payload
        "household_id": "h1",
        "graph": "dinner_plan",
    }
    assert seen["config"] == {"configurable": {"thread_id": JOB_ID}}


# --- execution edge cases --------------------------------------------------


def test_unreadable_stored_payload_fails_instead_of_redispatching(monkeypatch):
    def broken(connection, job_id, *, claim):
        raise ValueError("Job request payload must be a JSON object")

    monkeypatch.setattr(job_execution, "take_resuming_job", lambda c, j, *, claim: None)
    monkeypatch.setattr(job_execution, "take_queued_job", broken)
    conn = FakeConnection()

    status = job_execution.run_pending_job(
        JOB_ID, open_connection=opener(conn), invoke_graph=pytest.fail
    )

    assert status == "failed"
    sql, params = conn.executed[-1]
    assert "status IN ('queued', 'resuming')" in sql
    assert params == ("INVALID_STORED_JOB", JOB_ID)
    assert conn.commits == 1


def test_non_json_outcome_is_saved_as_failed_not_left_running(monkeypatch):
    monkeypatch.setattr(job_execution, "take_resuming_job", lambda c, j, *, claim: None)
    monkeypatch.setattr(job_execution, "take_queued_job", lambda c, j, *, claim: claimed())
    pending = SimpleNamespace(value={"kind": "approve_plan", "day": datetime.date(2026, 11, 27)})
    claim_conn, save_conn = FakeConnection(), FakeConnection()

    status = job_execution.run_pending_job(
        JOB_ID,
        open_connection=opener(claim_conn, save_conn),
        invoke_graph=lambda job, response: {"stage": "x", "__interrupt__": [pending]},
    )

    assert status == "saved"
    sql, params = save_conn.executed[-1]
    assert params[0] == "failed"
    assert params[6] == "GRAPH_EXECUTION_FAILED"
    assert params[-3:] == (JOB_ID, "h1", 2)


# --- idempotent creation ---------------------------------------------------


def create(conn, payload):
    return create_job_once(
        conn,
        household_id="h1",
        created_by="u1",
        request_path="/v1/households/{hid}/dinner-plans",
        idempotency_key=KEY,
        graph="dinner_plan",
        request_payload=payload,
    )


def stored_hash(payload):
    """Capture the hash the code reserves for ``payload``."""
    conn = FakeConnection(rows=[(None, None)])
    with pytest.raises(IdempotencyConflict):
        create(conn, payload)
    return conn.executed[0][1][4]


def test_first_request_creates_job_and_records_result():
    payload = {"meal_date": "2026-11-27"}
    conn = FakeConnection(rows=[(stored_hash(payload), None)])

    job_id, created = create(conn, payload)

    assert created is True
    assert UUID(job_id).version == 4
    statements = [sql.split()[0] for sql, _ in conn.executed]
    assert statements == ["INSERT", "SELECT", "INSERT", "UPDATE", "UPDATE"]
    assert json.loads(conn.executed[-1][1][0]) == {"job_id": job_id}
    assert conn.commits == 1


def test_same_key_same_input_replays_job():
    payload = {"meal_date": "2026-11-27"}
    conn = FakeConnection(rows=[(stored_hash(payload), json.dumps({"job_id": JOB_ID}))])

    assert create(conn, payload) == (JOB_ID, False)
    assert len(conn.executed) == 2  # reserve + read only, no new job


def test_same_key_different_input_conflicts_and_rolls_back():
    conn = FakeConnection(rows=[(stored_hash({"meal_date": "2026-11-27"}), None)])

    with pytest.raises(IdempotencyConflict):
        create(conn, {"meal_date": "2026-11-28"})
    assert conn.rollbacks == 1 and conn.commits == 0
