"""#102 ``recovery_point``: where a ``running`` job may restart after its Worker died.

Real graph A/B builders and an in-memory checkpointer produce each checkpoint
state; ``RunningJob`` mimics the ledger row R6 reads at that moment.
"""

import pytest
from graph_a_fakes import SOY, TOFU, Tools, menu, seen
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.recovery import RunningJob, recovery_point
from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger

HOUSEHOLD = "house-1"
MEAL_INPUT = {
    "child_id": "child-1",
    "meal_date": "2026-12-01",
    "plan": {"status": "approved", "plan_id": "plan-9", "menu": {"name": "두부 채소 카레"}},
}


def running(job_id, graph="dinner_plan", *, pending=None, accepted=None, version=2, gap=2):
    """Ledger row while a Worker holds the job (``status='running'``)."""
    pending = dict(pending or {})
    kind = pending.pop("kind", None)
    return RunningJob(
        job_id=job_id,
        graph=graph,
        status="running",
        version=version,
        accepted_input=accepted,
        accepted_version=None if accepted is None else version - gap,
        pending_type=kind,
        pending_payload=pending or None,
    )


@pytest.fixture
def saver():
    return InMemorySaver()


def dinner(saver):
    tools = Tools(menu([TOFU], [SOY]), results=[seen("tofu")])
    graph = build_graph("dinner_plan", tools, checkpointer=saver)
    return GraphRunner(graph, "dinner_plan", InMemoryJobLedger())


def test_first_start_without_checkpoint_goes_back_to_queued(saver):
    assert recovery_point(running("job-1"), checkpointer=saver) == {
        "action": "queued",
        "reason": "not_started",
    }


def test_first_start_with_a_checkpoint_needs_an_operator(saver):
    dinner(saver).start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})

    point = recovery_point(running("job-1"), checkpointer=saver)

    assert point == {"action": "manual", "reason": "checkpoint_after_start"}


def test_accepted_answer_with_checkpoint_on_the_same_question_resumes(saver):
    job = dinner(saver).start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    assert job.pending["kind"] == "choose_menu"

    row = running("job-1", pending=job.pending, accepted={"candidate_id": "C001"})

    assert recovery_point(row, checkpointer=saver) == {
        "action": "resuming",
        "reason": "pending_matches",
    }


def test_checkpoint_past_the_answered_question_is_not_replayed(saver):
    runner = dinner(saver)
    waiting = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    # The Worker applied the answer and reached the next question, then died
    # before saving the ledger: the ledger still shows choose_menu.
    after = runner.resume("job-1", HOUSEHOLD, "parent", waiting.version, {"candidate_id": "C001"})
    assert after.pending["kind"] == "submit_fridge_image"

    row = running("job-1", pending=waiting.pending, accepted={"candidate_id": "C001"})

    assert recovery_point(row, checkpointer=saver) == {
        "action": "manual",
        "reason": "checkpoint_advanced",
    }


def test_same_kind_with_different_content_is_not_a_match(saver):
    job = dinner(saver).start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    changed = {**job.pending, "options": []}

    row = running("job-1", pending=changed, accepted={"candidate_id": "C001"})

    assert recovery_point(row, checkpointer=saver)["reason"] == "checkpoint_advanced"


def test_another_save_after_the_answer_blocks_recovery(saver):
    job = dinner(saver).start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})

    row = running("job-1", pending=job.pending, accepted={"candidate_id": "C001"}, gap=3)

    assert recovery_point(row, checkpointer=saver) == {
        "action": "manual",
        "reason": "version_moved",
    }


def test_accepted_answer_without_any_checkpoint_needs_an_operator(saver):
    row = running("job-1", pending={"kind": "choose_menu"}, accepted={"candidate_id": "C001"})

    assert recovery_point(row, checkpointer=saver)["reason"] == "checkpoint_missing"


B1 = {"kind": "confirm_meal", "menu": {"name": "두부 채소 카레"}}
B1_LEDGER = {**B1, "child_id": "child-1", "plan_id": "plan-9"}  # #192 adds these


def test_meal_first_answer_without_checkpoint_resumes(saver):
    row = running("meal-1", "meal_record", pending=B1_LEDGER, accepted={"ate": True})

    assert recovery_point(row, checkpointer=saver) == {
        "action": "resuming",
        "reason": "meal_no_checkpoint",
    }


def test_meal_checkpoint_on_b1_matches_the_ledger_with_server_ids(saver):
    # B1 asks before any Tool runs, as when the Worker initializes the checkpoint.
    graph = build_graph("meal_record", None, checkpointer=saver)
    out = graph.invoke(MEAL_INPUT, {"configurable": {"thread_id": "meal-1"}})
    assert out["__interrupt__"][0].value == B1

    row = running("meal-1", "meal_record", pending=B1_LEDGER, accepted={"ate": True})

    assert recovery_point(row, checkpointer=saver)["action"] == "resuming"


def row(graph="dinner_plan", status="running", version=2, accepted=None, accepted_version=None):
    return RunningJob("job-1", graph, status, version, accepted, accepted_version, None, None)


@pytest.mark.parametrize(
    ("job", "reason"),
    [
        (row(status="resuming", version=3), "not_running"),
        (row(graph="no_such_graph"), "unknown_graph"),
        (row(accepted_version=1), "ledger_inconsistent"),  # version but no answer
        (row(version=3, accepted={"x": 1}, accepted_version=1), "ledger_inconsistent"),  # no kind
    ],
)
def test_rows_outside_the_rules_need_an_operator(saver, job, reason):
    assert recovery_point(job, checkpointer=saver) == {"action": "manual", "reason": reason}


def test_recovery_point_only_reads(saver):
    runner = dinner(saver)
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    config = {"configurable": {"thread_id": "job-1"}}
    before = saver.get_tuple(config).checkpoint["id"]

    recovery_point(
        running("job-1", pending=job.pending, accepted={"candidate_id": "C001"}),
        checkpointer=saver,
    )

    assert saver.get_tuple(config).checkpoint["id"] == before
