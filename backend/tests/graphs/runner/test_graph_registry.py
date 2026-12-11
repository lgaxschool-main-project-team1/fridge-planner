"""Worker -> graph registry -> graph A (R2 integration with R6 #50)."""

from contextlib import contextmanager, nullcontext
from unittest.mock import Mock

import pytest
from celery import Celery
from conftest import base_conditions
from langgraph.checkpoint.memory import InMemorySaver

from app.db.households.consents import ServiceConsentRequired
from app.graphs.graph_a import build_graph_a
from app.graphs.graph_b import build_graph_b
from app.graphs.graph_d import build_graph_d
from app.graphs.registry import GRAPH_BUILDERS, build_graph
from app.jobs.worker_claim import ClaimedJob
from app.worker import tasks as worker_tasks
from app.worker.config import JOB_TASK

JOB_ID = "3f2b6c1e-8a4d-4e2b-9c7a-1d2e3f4a5b6c"


class Tools:
    """R6 lookup and R3 ranking stand-ins: one menu offered."""

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": base_conditions(), "school_source_id": None}

    def build_school_meal(self, schedules, **kw):
        raise AssertionError("no school registered")

    def rank_menus(self, conditions, **kw):
        menu = {
            "candidate_id": "C001",
            "menu_id": "C001",
            "version": 1,
            "name": "두부 조림",
            "photo_targets": [],
            "manual_ingredients": [],
        }
        return {"candidates": [menu], "rejected": []}


def test_dinner_plan_runs_graph_a():
    assert GRAPH_BUILDERS["dinner_plan"] is build_graph_a


def test_meal_record_runs_graph_b():
    assert GRAPH_BUILDERS["meal_record"] is build_graph_b


def test_monthly_report_runs_graph_d():
    assert GRAPH_BUILDERS["monthly_report"] is build_graph_d


def test_unknown_graph_fails_loudly():
    with pytest.raises(ValueError, match="Unsupported graph"):
        build_graph("no_such_graph", Tools(), checkpointer=InMemorySaver())


@pytest.mark.parametrize("consented", [True, False])
def test_worker_starts_graph_a_only_with_service_consent(monkeypatch, consented):
    saver = InMemorySaver()

    @contextmanager
    def fake_saver():
        yield saver

    outputs = {}

    def fake_run(job_id, *, open_connection, invoke_graph, claim):
        payload = {"meal_date": "2026-12-01", "adult_lunch": "김치찌개", "adult_goal": "평소대로"}
        job = ClaimedJob(job_id, "h1", "dinner_plan", 2, payload)
        outputs["out"] = invoke_graph(job, None)
        return "saved"

    guard = Mock(side_effect=None if consented else ServiceConsentRequired)
    connection = Mock()
    monkeypatch.setattr(worker_tasks, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(worker_tasks, "require_service_consent", guard)
    monkeypatch.setattr(worker_tasks, "open_mysql_checkpointer", fake_saver)
    monkeypatch.setattr(worker_tasks, "run_pending_job", fake_run)
    app = Celery("test")
    worker_tasks.register_job_task(app, tools_for_job=lambda job: Tools())

    if not consented:
        with pytest.raises(ServiceConsentRequired):
            app.tasks[JOB_TASK].run(JOB_ID)
        assert outputs == {}
        assert saver.get_tuple({"configurable": {"thread_id": JOB_ID}}) is None
        return

    assert app.tasks[JOB_TASK].run(JOB_ID) == "saved"
    guard.assert_called_once_with(connection.cursor.return_value, "h1")

    # Graph A ran to its first wait point (A4 menu choice).
    (interrupt,) = outputs["out"]["__interrupt__"]
    assert interrupt.value["kind"] == "choose_menu"
    # Request fields survive in graph state (undeclared keys would be dropped).
    state = build_graph_a(Tools(), checkpointer=saver).get_state(
        {"configurable": {"thread_id": JOB_ID}}
    )
    assert state.values["meal_date"] == "2026-12-01"
    assert state.values["adult_lunch"] == "김치찌개"
    assert state.values["adult_goal"] == "평소대로"
    assert state.values["household_id"] == "h1"
