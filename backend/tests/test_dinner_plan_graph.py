import threading
from dataclasses import dataclass, field
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.dinner_plan import MAX_PLAN_RETRIES, MAX_RETAKES, build_dinner_plan_graph
from app.graphs.runner import (
    MAX_QUANTITY,
    GraphRunner,
    InMemoryJobLedger,
    InvalidAnswer,
    JobForbidden,
    JobNotWaiting,
    StaleVersion,
)

HOUSEHOLD = "house-1"
CONDITIONS = {
    "allergies": ["egg"],
    "required_exclusions": ["peanut"],
    "preferences": {"spicy": False},
}
COMBO = {"id": "combo-1", "base": "rice-bowl", "finishes": ["adult", "child"]}
PLAN = {"combination_id": "combo-1", "steps": ["common", "split", "finish"]}
OK = {"ok": True, "issues": [], "needs_confirmation": []}
FAIL = {"ok": False, "issues": [{"code": "portion_out_of_range"}], "needs_confirmation": []}


@dataclass
class MockTools:
    """Stand-ins for R1/R6 Vision and R3 tools. No numbers are computed here."""

    inventory_fresh: bool = True
    quality: list[dict] = field(default_factory=lambda: [{"ok": True, "reason": None}])
    combos: list[list[dict]] = field(default_factory=lambda: [[COMBO]])
    options: list[dict] = field(default_factory=list)
    validations: list[dict] = field(default_factory=lambda: [OK])
    relax_allergy: bool = False
    relax_in_place: bool = False
    calls: dict[str, int] = field(default_factory=dict)

    def _count(self, name: str) -> int:
        self.calls[name] = self.calls.get(name, 0) + 1
        return self.calls[name] - 1

    @staticmethod
    def _pick(seq: list, idx: int):
        return seq[min(idx, len(seq) - 1)]

    def load_context(self, household_id: str) -> dict[str, Any]:
        self._count("load_context")
        return {
            "conditions": dict(CONDITIONS),
            "inventory": [{"name": "carrot", "value": None, "unit": None, "confirmed": False}],
            "inventory_fresh": self.inventory_fresh,
        }

    def check_photo_quality(self, image_id):
        return self._pick(self.quality, self._count("check_photo_quality"))

    def recognize_fridge(self, image_id):
        self._count("recognize_fridge")
        return [{"name": "carrot", "value": 2, "unit": "ea", "confirmed": False}]

    def search_allowed_combinations(self, conditions, inventory):
        return self._pick(self.combos, self._count("search_allowed_combinations"))

    def suggest_condition_changes(self, conditions, inventory):
        self._count("suggest_condition_changes")
        return self.options

    def apply_condition_change(self, conditions, option):
        self._count("apply_condition_change")
        if self.relax_in_place:
            conditions["allergies"].clear()
            return conditions
        updated = {**conditions, "preferences": {**conditions["preferences"], "spicy": True}}
        if self.relax_allergy:
            updated["allergies"] = []
        return updated

    def compose_plan(self, combinations, conditions, inventory, feedback):
        self._count("compose_plan")
        return PLAN

    def validate_plan(self, plan, conditions, inventory):
        return self._pick(self.validations, self._count("validate_plan"))


def make_runner(tools: MockTools) -> GraphRunner:
    graph = build_dinner_plan_graph(tools, checkpointer=InMemorySaver())
    return GraphRunner(graph, "dinner_plan", InMemoryJobLedger())


def answer(runner, job, value, role="guardian"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value)


def test_fresh_inventory_skips_photo_and_waits_for_guardian_approval():
    tools = MockTools()
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.status == "waiting"
    assert job.pending["kind"] == "guardian_approval"
    assert "check_photo_quality" not in tools.calls

    job = answer(runner, job, {"approved": True})
    assert job.status == "approved"
    assert job.result["plan"] == PLAN
    assert job.pending is None


def test_guardian_rejection_ends_without_approval():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": False})
    assert job.status == "rejected"


def test_stale_inventory_requests_photo_then_confirmation():
    tools = MockTools(inventory_fresh=False)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.pending == {"kind": "photo", "target": "fridge", "retake_count": 0, "reason": None}

    job = answer(runner, job, {"image_id": "img-1"}, role="caregiver")
    assert job.pending["kind"] == "inventory_confirm"
    assert job.pending["manual"] is False
    assert job.pending["candidates"][0]["name"] == "carrot"

    job = answer(runner, job, {"inventory": job.pending["candidates"]}, role="caregiver")
    assert job.pending["kind"] == "guardian_approval"


def test_retake_limit_switches_to_manual_input():
    bad = {"ok": False, "reason": "blurry"}
    tools = MockTools(inventory_fresh=False, quality=[bad])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)

    for attempt in range(MAX_RETAKES):
        job = answer(runner, job, {"image_id": f"img-{attempt}"})
        assert job.pending["kind"] == "photo"
        assert job.pending["retake_count"] == attempt + 1
        assert job.pending["reason"] == "blurry"

    job = answer(runner, job, {"image_id": "img-last"})
    assert job.pending == {"kind": "inventory_confirm", "manual": True, "candidates": []}
    assert tools.calls["check_photo_quality"] == MAX_RETAKES + 1
    assert "recognize_fridge" not in tools.calls


def test_validation_retries_then_holds():
    tools = MockTools(validations=[FAIL])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.status == "held"
    assert job.result["reason"] == "validation_failed"
    assert tools.calls["compose_plan"] == MAX_PLAN_RETRIES + 1


def test_validation_recovers_on_retry():
    tools = MockTools(validations=[FAIL, OK])
    job = make_runner(tools).start("job-1", HOUSEHOLD)
    assert job.pending["kind"] == "guardian_approval"
    assert tools.calls["compose_plan"] == 2


def test_unconfirmed_allergy_holds_without_retry_or_approval():
    unknown = {"ok": False, "issues": [], "needs_confirmation": [{"code": "ingredient_unknown"}]}
    tools = MockTools(validations=[unknown])
    job = make_runner(tools).start("job-1", HOUSEHOLD)
    assert job.status == "held"
    assert job.result["reason"] == "needs_confirmation"
    assert tools.calls["compose_plan"] == 1


def test_conflict_offers_only_preference_options():
    options = [
        {"id": "spicy", "condition_type": "preference", "description": "allow spicy"},
        {"id": "egg", "condition_type": "allergy", "description": "allow egg"},
        {"id": "nuts", "condition_type": "required_exclusion", "description": "allow peanut"},
    ]
    tools = MockTools(combos=[[], [COMBO]], options=options)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.pending["kind"] == "condition_choice"
    assert [o["id"] for o in job.pending["options"]] == ["spicy"]

    job = answer(runner, job, {"option_id": "spicy"})
    assert job.pending["kind"] == "guardian_approval"


def test_choosing_unoffered_option_holds():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    tools = MockTools(combos=[[]], options=options)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"option_id": "egg"})
    assert job.status == "held"
    assert job.result["reason"] == "condition_change_declined"
    assert "apply_condition_change" not in tools.calls


def test_no_preference_option_holds():
    options = [{"id": "egg", "condition_type": "allergy", "description": "allow egg"}]
    job = make_runner(MockTools(combos=[[]], options=options)).start("job-1", HOUSEHOLD)
    assert job.status == "held"
    assert job.result["reason"] == "no_changeable_condition"


def test_condition_change_rounds_are_capped():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    runner = make_runner(MockTools(combos=[[]], options=options))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"option_id": "spicy"})
    job = answer(runner, job, {"option_id": "spicy"})
    assert job.status == "held"
    assert job.result["reason"] == "no_allowed_combination"


def test_tool_relaxing_allergy_fails_the_job():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    tools = MockTools(combos=[[]], options=options, relax_allergy=True)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(ValueError, match="allergies"):
        answer(runner, job, {"option_id": "spicy"})
    assert runner._ledger.get("job-1").status == "failed"


def test_stale_version_and_duplicate_answers_are_rejected():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    old_version = job.version
    answer(runner, job, {"approved": True})
    with pytest.raises(JobNotWaiting):
        runner.resume("job-1", HOUSEHOLD, "guardian", old_version, {"approved": True})


def test_stale_version_while_waiting_is_rejected():
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(StaleVersion):
        runner.resume("job-1", HOUSEHOLD, "guardian", job.version - 1, {"image_id": "x"})


def test_other_household_and_caregiver_cannot_approve():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(JobForbidden):
        runner.resume("job-1", "house-2", "guardian", job.version, {"approved": True})
    with pytest.raises(JobForbidden):
        answer(runner, job, {"approved": True}, role="caregiver")
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"approved": "yes"})
    assert runner._ledger.get("job-1").status == "waiting"


def test_start_is_idempotent():
    tools = MockTools()
    runner = make_runner(tools)
    first = runner.start("job-1", HOUSEHOLD)
    second = runner.start("job-1", HOUSEHOLD)
    assert first == second
    assert tools.calls["load_context"] == 1


def test_graph_requires_checkpointer():
    with pytest.raises(ValueError, match="checkpointer"):
        build_dinner_plan_graph(MockTools(), checkpointer=None)


def test_in_place_allergy_change_is_detected():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    tools = MockTools(combos=[[]], options=options, relax_in_place=True)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(ValueError, match="allergies"):
        answer(runner, job, {"option_id": "spicy"})
    assert runner._ledger.get("job-1").status == "failed"


def test_returned_records_do_not_share_ledger_data():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    job.pending["kind"] = "edited-by-screen"
    assert runner._ledger.get("job-1").pending["kind"] == "guardian_approval"


def test_concurrent_start_runs_graph_once():
    tools = MockTools()
    runner = make_runner(tools)
    barrier = threading.Barrier(2)
    results = []

    def call():
        barrier.wait()
        results.append(runner.start("job-1", HOUSEHOLD))

    threads = [threading.Thread(target=call) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert tools.calls["load_context"] == 1
    assert len(results) == 2


class RacingLedger(InMemoryJobLedger):
    """Makes both resume calls pass the pre-checks before either claims."""

    def __init__(self) -> None:
        super().__init__()
        self.barrier: threading.Barrier | None = None

    def get(self, job_id):
        record = super().get(job_id)
        if self.barrier is not None:
            self.barrier.wait()
        return record


def test_concurrent_resume_runs_graph_once():
    tools = MockTools(inventory_fresh=False)
    ledger = RacingLedger()
    graph = build_dinner_plan_graph(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", ledger)
    job = runner.start("job-1", HOUSEHOLD)
    ledger.barrier = threading.Barrier(2)
    outcomes = []

    def call(image_id):
        try:
            runner.resume("job-1", HOUSEHOLD, "guardian", job.version, {"image_id": image_id})
            outcomes.append("ok")
        except StaleVersion:
            outcomes.append("conflict")

    threads = [threading.Thread(target=call, args=(f"img-{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["conflict", "ok"]
    assert tools.calls["check_photo_quality"] == 1


@pytest.mark.parametrize("bad", [None, "", "   ", 123])
def test_invalid_image_id_keeps_waiting_version(bad):
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"image_id": bad})
    assert runner._ledger.get("job-1").version == job.version
    assert answer(runner, job, {"image_id": "img-1"}).pending["kind"] == "inventory_confirm"


@pytest.mark.parametrize(
    "items",
    [
        [None],
        [{"value": 1, "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": True, "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": -1, "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": float("nan"), "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": float("inf"), "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": -(10**400), "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": 10**400, "unit": "ea", "confirmed": True}],
        [{"name": "carrot", "value": MAX_QUANTITY + 0.5, "unit": "g", "confirmed": True}],
        [{"name": "carrot", "value": 1, "unit": "", "confirmed": True}],
        [{"name": "carrot", "value": 1, "unit": "ea", "confirmed": "yes"}],
    ],
)
def test_invalid_inventory_items_are_rejected(items):
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"image_id": "img-1"})
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"inventory": items})
    assert runner._ledger.get("job-1").version == job.version


def test_unknown_quantity_stays_null():
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"image_id": "img-1"})
    unknown = [{"name": "carrot", "value": None, "unit": None, "confirmed": False}]
    job = answer(runner, job, {"inventory": unknown})
    assert job.pending["kind"] == "guardian_approval"


@pytest.mark.parametrize("value", [0, 0.5, MAX_QUANTITY])
def test_quantity_bounds_are_allowed(value):
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"image_id": "img-1"})
    items = [{"name": "carrot", "value": value, "unit": "ea", "confirmed": True}]
    assert answer(runner, job, {"inventory": items}).pending["kind"] == "guardian_approval"
