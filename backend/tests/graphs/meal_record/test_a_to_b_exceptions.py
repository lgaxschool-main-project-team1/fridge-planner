"""#125 exception paths across graph A (dinner plan) and graph B (meal record).

Both graphs share one in-memory job ledger and checkpointer, as in the
#169 happy path. Each test checks that a refused or late answer changes
nothing that the next step relies on: ledger status and version, saved
records, and whether graph B can start at all.
"""

import pytest
from conftest import base_conditions
from graph_a_fakes import SOY, TOFU, menu, plan_ok, plan_with, seen
from graph_a_fakes import Tools as DinnerPlanTools
from langgraph.checkpoint.memory import InMemorySaver
from test_graph_b import INPUT, Tools

from app.graphs.registry import build_graph
from app.graphs.runner import (
    GraphRunner,
    InMemoryJobLedger,
    JobForbidden,
    JobNotWaiting,
    StaleVersion,
)

HOUSEHOLD = "house-1"
ALLERGEN_HIT = {"code": "allergen_hit", "rule": "allergy", "target": {}, "message": ""}
SERVED = {
    "name": "두부 브로콜리 조림",
    "challenge_vegetable": "브로콜리",
    "food_groups": ["단백질", "채소"],
}


class HouseholdTools(DinnerPlanTools):
    """Graph A doubles whose stored allergies can change while a job waits.

    ``recheck_plan`` behaves like R3 for one rule only: a registered soy
    allergy is an ``allergen_hit`` for this tofu-and-soy-sauce menu.
    """

    def __init__(self):
        super().__init__(menu([TOFU], [SOY]), results=[seen("tofu")])
        self.allergies: list[str] = []

    def load_menu_context(self, household_id, meal_date):
        assert (household_id, meal_date) == (HOUSEHOLD, INPUT["meal_date"])
        conditions = base_conditions(allergies=list(self.allergies))
        return {"conditions": conditions, "school_source_id": None}

    def recheck_plan(self, menu_id, version, conditions, presence, **kw):
        self.a8_calls.append({"menu_id": menu_id, "conditions": conditions, **kw})
        if "대두" in conditions["allergies"]:
            return plan_with(issues=[ALLERGEN_HIT])
        return {**plan_ok(), **SERVED}


def reply(runner, job, value, role="parent", version=None):
    expected = job.version if version is None else version
    actor = "parent-1" if role == "parent" else "member-1"
    return runner.resume(job.job_id, HOUSEHOLD, role, expected, value, actor_id=actor)


def unchanged(ledger, job):
    """The ledger row is exactly what the caller last saw."""
    row = ledger.get(job.job_id)
    return (row.status, row.version, row.pending) == (job.status, job.version, job.pending)


@pytest.fixture
def shared():
    return InMemoryJobLedger(), InMemorySaver()


def plan_until_approval(shared, tools):
    ledger, checkpointer = shared
    graph = build_graph("dinner_plan", tools, checkpointer=checkpointer)
    runner = GraphRunner(graph, "dinner_plan", ledger)
    job = runner.start("dinner-job", HOUSEHOLD, {"meal_date": INPUT["meal_date"]})
    job = reply(runner, job, {"candidate_id": "C001"})
    job = reply(runner, job, {"image_id": "img-1"})
    job = reply(runner, job, {"items": [{"ingredient_id": "soy_sauce", "present": True}]})
    assert job.pending["kind"] == "approve_plan"
    return runner, job


def start_meal_record(shared, plan, tools=None):
    ledger, checkpointer = shared
    tools = tools or Tools()
    graph = build_graph("meal_record", tools, checkpointer=checkpointer)
    runner = GraphRunner(graph, "meal_record", ledger)
    meal_input = {**INPUT, "plan": {**plan, "plan_id": "plan-9"}}
    return tools, runner, runner.start("meal-job", HOUSEHOLD, meal_input)


def at_taste(shared):
    runner_a, job_a = plan_until_approval(shared, HouseholdTools())
    job_a = reply(runner_a, job_a, {"approved": True})
    tools, runner, job = start_meal_record(shared, job_a.result)
    job = reply(runner, job, {"ate": True}, role="member")
    job = reply(runner, job, {"image_id": None}, role="member")
    assert job.pending["kind"] == "confirm_taste"
    return tools, runner, job


def test_allergy_added_while_waiting_holds_the_plan_and_blocks_graph_b(shared):
    tools = HouseholdTools()
    runner_a, job_a = plan_until_approval(shared, tools)
    tools.allergies = ["대두"]  # parent registers a soy allergy during the A9 wait

    job_a = reply(runner_a, job_a, {"approved": True})

    assert tools.a8_calls[-1]["conditions"]["allergies"] == ["대두"]  # A9 read the latest
    assert (job_a.status, job_a.result_status) == ("done", "held")
    assert job_a.result["reason"] == "validation_failed"
    assert job_a.result["details"]["issues"] == [ALLERGEN_HIT]
    assert "menu" not in job_a.result  # nothing for graph B to record

    # Even if a caller forwarded this result, graph B refuses a plan that is not approved.
    meal_tools = Tools()
    with pytest.raises(ValueError, match="approved dinner plan"):
        start_meal_record(shared, job_a.result, meal_tools)
    ledger, _ = shared
    assert (ledger.get("meal-job").status, ledger.get("meal-job").pending) == ("failed", None)
    assert "save" not in meal_tools.calls


def test_member_cannot_approve_and_the_parent_still_can_at_the_same_version(shared):
    ledger, _ = shared
    runner_a, job_a = plan_until_approval(shared, HouseholdTools())

    with pytest.raises(JobForbidden):
        reply(runner_a, job_a, {"approved": True}, role="member")
    assert unchanged(ledger, job_a)

    job_a = reply(runner_a, job_a, {"approved": True})
    assert (job_a.status, job_a.result_status) == ("done", "approved")
    assert job_a.result["menu"]["name"] == SERVED["name"]


def test_old_version_is_refused_without_running_the_graph_again(shared):
    ledger, checkpointer = shared
    tools = HouseholdTools()
    graph = build_graph("dinner_plan", tools, checkpointer=checkpointer)
    runner = GraphRunner(graph, "dinner_plan", ledger)
    job = runner.start("dinner-job", HOUSEHOLD, {"meal_date": INPUT["meal_date"]})
    choose = job
    job = reply(runner, job, {"candidate_id": "C001"})
    assert job.pending["kind"] == "submit_fridge_image"

    with pytest.raises(StaleVersion):  # API: 409 VERSION_CONFLICT
        reply(runner, job, {"candidate_id": "C001"}, version=choose.version)
    assert unchanged(ledger, job)

    job = reply(runner, job, {"image_id": "img-1"})
    assert tools.vision_requests == [["tofu"]]  # one photo, read once


def test_resent_approval_after_done_changes_nothing(shared):
    ledger, _ = shared
    runner_a, job_a = plan_until_approval(shared, HouseholdTools())
    waiting = job_a
    job_a = reply(runner_a, job_a, {"approved": True})

    with pytest.raises(JobNotWaiting):  # the double-tapped approval
        reply(runner_a, waiting, {"approved": True})
    assert unchanged(ledger, job_a)
    assert runner_a.start("dinner-job", HOUSEHOLD, {}).result == job_a.result


def test_member_cannot_confirm_the_taste_and_nothing_is_saved(shared):
    ledger, _ = shared
    tools, runner, job = at_taste(shared)

    with pytest.raises(JobForbidden):
        reply(runner, job, {"tasted_knowingly": True}, role="member")
    assert unchanged(ledger, job)
    assert "save" not in tools.calls

    job = reply(runner, job, {"tasted_knowingly": True})
    ((record, _),) = tools.calls["save"]
    assert (record["status"], record["tasted_knowingly"]) == ("confirmed", True)


def test_taste_deadline_then_a_late_parent_answer_saves_once(shared):
    tools, runner, job = at_taste(shared)

    done = runner.close_on_deadline(job.job_id, job.version, tools.save_meal_record)
    assert (done.result_status, done.result["deadline_passed"]) == ("approved", True)

    with pytest.raises(JobNotWaiting):  # the parent answers after the deadline
        reply(runner, job, {"tasted_knowingly": True})
    assert runner.close_on_deadline(job.job_id, job.version, tools.save_meal_record) is None

    ((record, saved_job_id),) = tools.calls["save"]
    assert saved_job_id == "meal-job"
    assert (record["plan_id"], record["tasted_knowingly"]) == ("plan-9", None)
    assert record["food_groups"] == SERVED["food_groups"]  # from the A9 result
