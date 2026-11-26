import threading
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.dinner_plan import MAX_PLAN_RETRIES, MAX_RETAKES, build_dinner_plan_graph
from app.graphs.fridge_check import build_fridge_check_graph
from app.graphs.menu_choice import build_menu_choice_graph
from app.graphs.runner import (
    ALLOWED_ROLES,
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

    def apply_resolutions(self, conditions, resolutions):
        self._count("apply_resolutions")
        if self.relax_in_place:
            conditions["allergies"].clear()
            return conditions
        return {**conditions, "ingredient_facts": [r["id"] for r in resolutions]}


def make_runner(tools: MockTools) -> GraphRunner:
    graph = build_dinner_plan_graph(tools, checkpointer=InMemorySaver())
    return GraphRunner(graph, "dinner_plan", InMemoryJobLedger())


def answer(runner, job, value, role="parent", *, actor_id=None):
    # Ingredient confirmations must name the confirmer.
    if actor_id is None and ("resolutions" in value or "items" in value):
        actor_id = "test-user"
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value, actor_id=actor_id)


def test_fresh_inventory_skips_photo_and_waits_for_parent_approval():
    tools = MockTools()
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.status == "waiting"
    assert job.pending["kind"] == "approve_plan"
    assert "check_photo_quality" not in tools.calls

    job = answer(runner, job, {"approved": True})
    assert (job.status, job.result_status) == ("done", "approved")
    assert job.result["plan"] == PLAN
    assert job.pending is None


def test_parent_rejection_ends_without_approval():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": False})
    assert (job.status, job.result_status) == ("done", "rejected")


def test_stale_inventory_requests_photo_then_confirmation():
    tools = MockTools(inventory_fresh=False)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.pending == {
        "kind": "submit_fridge_image",
        "target": "fridge",
        "retake_count": 0,
        "reason": None,
    }

    job = answer(runner, job, {"image_id": "img-1"})
    assert job.pending["kind"] == "inventory_confirm"
    assert job.pending["manual"] is False
    assert job.pending["candidates"][0]["name"] == "carrot"

    job = answer(runner, job, {"inventory": job.pending["candidates"]})
    assert job.pending["kind"] == "approve_plan"


def test_retake_limit_switches_to_manual_input():
    bad = {"ok": False, "reason": "blurry"}
    tools = MockTools(inventory_fresh=False, quality=[bad])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)

    for attempt in range(MAX_RETAKES):
        job = answer(runner, job, {"image_id": f"img-{attempt}"})
        assert job.pending["kind"] == "submit_fridge_image"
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
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert tools.calls["compose_plan"] == MAX_PLAN_RETRIES + 1


def test_validation_recovers_on_retry():
    tools = MockTools(validations=[FAIL, OK])
    job = make_runner(tools).start("job-1", HOUSEHOLD)
    assert job.pending["kind"] == "approve_plan"
    assert tools.calls["compose_plan"] == 2


def test_unresolvable_ingredient_holds_without_retry_or_approval():
    unknown = {"ok": False, "issues": [], "needs_confirmation": [{"code": "ingredient_unknown"}]}
    tools = MockTools(validations=[unknown])
    job = make_runner(tools).start("job-1", HOUSEHOLD)
    assert (job.status, job.result_status) == ("done", "held")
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
    assert job.pending["kind"] == "choose_alternative"
    assert [o["id"] for o in job.pending["options"]] == ["spicy"]

    job = answer(runner, job, {"option_id": "spicy"})
    assert job.pending["kind"] == "approve_plan"


def test_declining_alternative_with_null_holds():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    tools = MockTools(combos=[[]], options=options)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"option_id": None})
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "condition_change_declined"
    assert "apply_condition_change" not in tools.calls


@pytest.mark.parametrize("bad", ["egg", "", 1, ["spicy"]])
def test_unoffered_alternative_is_rejected(bad):
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    tools = MockTools(combos=[[]], options=options)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"option_id": bad})
    assert "apply_condition_change" not in tools.calls
    # Rejected before the claim, so the same version can still decline.
    job = answer(runner, job, {"option_id": None})
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "condition_change_declined"


SPICY = {"id": "spicy", "condition_type": "preference", "description": "allow spicy"}


def reach_wait_point(kind):
    """Return (runner, job waiting at ``kind``, a valid parent answer)."""
    setups = {
        "submit_fridge_image": (MockTools(inventory_fresh=False), [], {"image_id": "img-1"}),
        "inventory_confirm": (
            MockTools(inventory_fresh=False),
            [{"image_id": "img-1"}],
            {"inventory": []},
        ),
        "choose_alternative": (
            MockTools(combos=[[], [COMBO]], options=[SPICY]),
            [],
            {"option_id": "spicy"},
        ),
        "resolve_ingredients": (MockTools(validations=[NEEDS_LABEL, OK]), [], RESOLVED),
        "approve_plan": (MockTools(), [], {"approved": True}),
    }
    if kind == "confirm_ingredients":
        # Served by the A5-A6 loop (fridge_check), not yet wired into graph A.
        return reach_fridge_question()
    if kind == "choose_menu":
        # Served by the A1-A4 draft (menu_choice), not yet wired into graph A.
        return reach_menu_choice()
    # A new wait point without a setup here fails the test instead of being skipped.
    tools, before, valid = setups[kind]
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    for value in before:
        job = answer(runner, job, value)
    assert job.pending["kind"] == kind
    return runner, job, valid


class _SeenNothing:
    """Fridge tools where the photo is fine but tofu is not visible."""

    def check_photo_quality(self, image_id):
        return {"ok": True, "reason": None}

    def recognize_ingredients(self, image_id, required):
        result = {
            "ingredient_id": "tofu",
            "status": "not_seen",
            "reason": "no_visible_evidence",
            "retake_hint": {"fridge_zone": None, "frame_region": None},
        }
        return {"photo_quality": "ok", "photo_issues": [], "ingredient_results": [result]}


class _OneMenu:
    """A1-A4 tools that offer a single ranked menu."""

    def load_menu_context(self, household_id, meal_date):
        return {"conditions": dict(CONDITIONS), "school_source_id": None}

    def build_school_meal(self, schedules, **kw):
        raise AssertionError("no school registered")

    def rank_menus(self, conditions, **kw):
        menu = {
            "candidate_id": "C001",
            "menu_id": "C001",
            "version": 1,
            "name": "카레",
            "photo_targets": [],
            "manual_ingredients": [],
        }
        return {"candidates": [menu], "rejected": []}


def reach_menu_choice():
    graph = build_menu_choice_graph(_OneMenu(), checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start("job-1", HOUSEHOLD, {"meal_date": "2026-12-01"})
    assert job.pending["kind"] == "choose_menu"
    return runner, job, {"candidate_id": "C001"}


def reach_fridge_question():
    graph = build_fridge_check_graph(_SeenNothing(), checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())
    job = runner.start(
        "job-1", HOUSEHOLD, {"required_ingredients": [{"ingredient_id": "tofu", "name": "두부"}]}
    )
    job = answer(runner, job, {"image_id": "img-1"})
    assert job.pending["kind"] == "confirm_ingredients"
    return runner, job, {"items": [{"ingredient_id": "tofu", "present": True}]}


@pytest.mark.parametrize("kind", sorted(ALLOWED_ROLES))
def test_member_cannot_answer_until_rights_are_agreed(kind):
    runner, job, valid = reach_wait_point(kind)
    with pytest.raises(JobForbidden):
        answer(runner, job, valid, role="member")
    # Rejected before the claim, so the parent can answer at the same version.
    after = answer(runner, job, valid)
    assert after.version > job.version
    assert after.accepted_by["role"] == "parent"


def test_no_preference_option_holds():
    options = [{"id": "egg", "condition_type": "allergy", "description": "allow egg"}]
    job = make_runner(MockTools(combos=[[]], options=options)).start("job-1", HOUSEHOLD)
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "no_changeable_condition"


def test_condition_change_rounds_are_capped():
    options = [{"id": "spicy", "condition_type": "preference", "description": "allow spicy"}]
    runner = make_runner(MockTools(combos=[[]], options=options))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"option_id": "spicy"})
    job = answer(runner, job, {"option_id": "spicy"})
    assert (job.status, job.result_status) == ("done", "held")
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
        runner.resume("job-1", HOUSEHOLD, "parent", old_version, {"approved": True})


def test_stale_version_while_waiting_is_rejected():
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(StaleVersion):
        runner.resume("job-1", HOUSEHOLD, "parent", job.version - 1, {"image_id": "x"})


def test_other_household_and_member_cannot_approve():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(JobForbidden):
        runner.resume("job-1", "house-2", "parent", job.version, {"approved": True})
    with pytest.raises(JobForbidden):
        answer(runner, job, {"approved": True}, role="member")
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
    assert runner._ledger.get("job-1").pending["kind"] == "approve_plan"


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
            runner.resume("job-1", HOUSEHOLD, "parent", job.version, {"image_id": image_id})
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
    assert job.pending["kind"] == "approve_plan"


@pytest.mark.parametrize("value", [0, 0.5, MAX_QUANTITY])
def test_quantity_bounds_are_allowed(value):
    runner = make_runner(MockTools(inventory_fresh=False))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"image_id": "img-1"})
    items = [{"name": "carrot", "value": value, "unit": "ea", "confirmed": True}]
    assert answer(runner, job, {"inventory": items}).pending["kind"] == "approve_plan"


# --- Agreed 2026-11-21: status model, resolve_ingredients, validation_failed ---

LABEL_CHECK = {
    "id": "nc-1",
    "code": "ingredient_unknown",
    "question": "check the sauce label",
    "resolvable": True,
}
NEEDS_LABEL = {"ok": False, "issues": [], "needs_confirmation": [LABEL_CHECK]}
RESOLVED = {
    "resolutions": [
        {"id": "nc-1", "outcome": "resolved", "basis": "product_label", "data": {"egg": False}}
    ]
}


class RecordingLedger(InMemoryJobLedger):
    def __init__(self) -> None:
        super().__init__()
        self.statuses: list[str] = []

    def create_if_absent(self, record):
        stored, created = super().create_if_absent(record)
        self.statuses.append(stored.status)
        return stored, created

    def claim_waiting(self, *args):
        claimed = super().claim_waiting(*args)
        if claimed:
            self.statuses.append(claimed.status)
        return claimed

    def update_if(self, record, expected_status, expected_version):
        saved = super().update_if(record, expected_status, expected_version)
        self.statuses.append(saved.status)
        return saved


def test_status_flow_queued_running_waiting_resuming_done():
    ledger = RecordingLedger()
    graph = build_dinner_plan_graph(MockTools(), checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", ledger)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": True})
    assert ledger.statuses == ["queued", "running", "waiting", "resuming", "running", "done"]
    assert (job.status, job.result_status) == ("done", "approved")


def test_expired_job_cannot_be_resumed():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    expired = runner._ledger.expire("job-1", job.version)
    assert expired.status == "expired"
    with pytest.raises(JobNotWaiting):
        runner.resume("job-1", HOUSEHOLD, "parent", expired.version, {"approved": True})


def test_only_waiting_or_resuming_jobs_expire():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": True})
    assert runner._ledger.expire("job-1", job.version) is None
    assert runner._ledger.get("job-1").status == "done"


def test_worker_cannot_overwrite_expired_job():
    runner = make_runner(MockTools())
    job = runner.start("job-1", HOUSEHOLD)
    runner._ledger.expire("job-1", job.version)
    finished = replace(job, status="done", version=job.version + 1)
    with pytest.raises(StaleVersion):
        runner._ledger.update_if(finished, "waiting", job.version)
    assert runner._ledger.get("job-1").status == "expired"


def test_resolvable_ingredient_waits_then_revalidates():
    tools = MockTools(validations=[NEEDS_LABEL, OK])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.pending == {
        "kind": "resolve_ingredients",
        "items": [
            {"id": "nc-1", "code": "ingredient_unknown", "question": "check the sauce label"}
        ],
    }
    job = answer(runner, job, RESOLVED)
    assert job.pending["kind"] == "approve_plan"
    assert tools.calls["validate_plan"] == 2
    assert tools.calls["compose_plan"] == 1


@pytest.mark.parametrize("product_changed", [False, True])
def test_approval_reuses_label_confirmation_only_for_unchanged_context(product_changed):
    class LabelTools(MockTools):
        product_id = "original"

        def load_context(self, household_id):
            context = super().load_context(household_id)
            context["conditions"]["product_id"] = self.product_id
            return context

        def validate_plan(self, plan, conditions, inventory):
            self._count("validate_plan")
            return OK if conditions.get("ingredient_facts") == ["nc-1"] else NEEDS_LABEL

    tools = LabelTools()
    runner = make_runner(tools)
    job = answer(runner, runner.start("job-1", HOUSEHOLD), RESOLVED)
    assert job.pending["kind"] == "approve_plan"
    if product_changed:
        tools.product_id = "replacement"

    job = answer(runner, job, {"approved": True})

    assert tools.calls["load_context"] == 2
    assert tools.calls["validate_plan"] == 3
    assert job.result_status == ("held" if product_changed else "approved")
    if product_changed:
        assert job.result["reason"] == "needs_confirmation"
    assert job.result["ingredient_confirmations"][0]["id"] == "nc-1"


def test_approval_holds_as_needs_confirmation_when_inventory_goes_stale():
    tools = MockTools()
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    assert job.pending["kind"] == "approve_plan"
    tools.inventory_fresh = False

    job = answer(runner, job, {"approved": True})

    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    assert job.result["details"]["inventory_stale"] is True


def test_unresolved_answer_holds_with_needs_confirmation():
    runner = make_runner(MockTools(validations=[NEEDS_LABEL]))
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"resolutions": [{"id": "nc-1", "outcome": "unresolved"}]})
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"


def test_mixed_resolution_preserves_confirmation_without_applying_changes():
    labels = {
        **NEEDS_LABEL,
        "needs_confirmation": [LABEL_CHECK, {**LABEL_CHECK, "id": "nc-2"}],
    }
    tools = MockTools(validations=[labels])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(
        runner,
        job,
        {"resolutions": [*RESOLVED["resolutions"], {"id": "nc-2", "outcome": "unresolved"}]},
    )
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    assert tools.calls.get("apply_resolutions", 0) == 0
    (confirmation,) = job.result["ingredient_confirmations"]
    assert confirmation["id"] == "nc-1"
    assert confirmation["basis"] == "product_label"
    assert confirmation["data"] == {"egg": False}
    assert confirmation["confirmed_by"] == {"role": "parent", "id": "test-user"}
    assert confirmation["confirmed_at"]


def test_still_unclear_after_resolution_holds():
    tools = MockTools(validations=[NEEDS_LABEL, NEEDS_LABEL])
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, RESOLVED)
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "needs_confirmation"
    assert tools.calls["apply_resolutions"] == 1
    (confirmation,) = runner._ledger.get("job-1").result["ingredient_confirmations"]
    assert confirmation["confirmed_by"] == {"role": "parent", "id": "test-user"}
    assert confirmation["basis"] == "product_label"
    assert confirmation["data"] == {"egg": False}


def test_mixed_resolvable_items_hold_immediately():
    mixed = {
        "ok": False,
        "issues": [],
        "needs_confirmation": [LABEL_CHECK, {"id": "nc-2", "code": "allergy_unknown"}],
    }
    job = make_runner(MockTools(validations=[mixed])).start("job-1", HOUSEHOLD)
    assert (job.status, job.result_status) == ("done", "held")


def test_only_parent_resolves_ingredients():
    runner = make_runner(MockTools(validations=[NEEDS_LABEL, OK]))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(JobForbidden):
        answer(runner, job, RESOLVED, role="member")


@pytest.mark.parametrize(
    "bad",
    [
        {"resolutions": []},
        {"resolutions": [{"id": "nc-1", "outcome": []}]},
        {"resolutions": [{"id": "nc-1", "outcome": "resolved", "basis": {}}]},
        {"resolutions": [{"id": "other", "outcome": "resolved"}]},
        {"resolutions": [{"id": "nc-1", "outcome": "maybe"}]},
        {"resolutions": [{"id": "nc-1", "outcome": "resolved", "data": "egg"}]},
        {"resolutions": [{"id": "nc-1", "outcome": "resolved", "basis": "product_label"}] * 2},
        {"resolutions": [{"id": "nc-1", "outcome": "resolved"}]},
        {"resolutions": [{"id": "nc-1", "outcome": "resolved", "basis": "guess"}]},
        {**RESOLVED, "confirmed_by": {"role": "parent", "id": "forged"}},
    ],
)
def test_invalid_resolutions_are_rejected(bad):
    runner = make_runner(MockTools(validations=[NEEDS_LABEL, OK]))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer):
        answer(runner, job, bad)
    assert runner._ledger.get("job-1").version == job.version


@pytest.mark.parametrize("actor_id", [None, " "])
def test_resolution_requires_actor_id(actor_id):
    runner = make_runner(MockTools(validations=[NEEDS_LABEL, OK]))
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer, match="confirmer ID"):
        runner.resume("job-1", HOUSEHOLD, "parent", job.version, RESOLVED, actor_id=actor_id)
    assert runner._ledger.get("job-1") == job


def test_resolution_cannot_relax_allergies():
    tools = MockTools(validations=[NEEDS_LABEL, OK], relax_in_place=True)
    runner = make_runner(tools)
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(ValueError, match="allergies"):
        answer(runner, job, RESOLVED)
    assert runner._ledger.get("job-1").status == "failed"


def test_validation_failed_result_lists_issues_for_parent():
    tools = MockTools(validations=[FAIL])
    job = make_runner(tools).start("job-1", HOUSEHOLD)
    assert (job.status, job.result_status) == ("done", "held")
    assert job.result["reason"] == "validation_failed"
    assert job.result["details"]["issues"] == [{"code": "portion_out_of_range"}]
    assert job.pending is None  # no extra wait point; the parent starts a new job


def test_resolution_records_who_when_and_basis():
    tools = MockTools(validations=[NEEDS_LABEL, OK])
    graph = build_dinner_plan_graph(tools, checkpointer=InMemorySaver())
    runner = GraphRunner(
        graph, "dinner_plan", InMemoryJobLedger(), clock=lambda: "2026-11-21T09:00:00+00:00"
    )
    job = runner.start("job-1", HOUSEHOLD)
    job = runner.resume("job-1", HOUSEHOLD, "parent", job.version, RESOLVED, actor_id="user-7")
    job = answer(runner, job, {"approved": True})
    assert job.result["ingredient_confirmations"] == [
        {
            "id": "nc-1",
            "basis": "product_label",
            "data": {"egg": False},
            "confirmed_by": {"role": "parent", "id": "user-7"},
            "confirmed_at": "2026-11-21T09:00:00+00:00",
        }
    ]
    assert job.accepted_by == {"role": "parent", "id": None}  # last answer: approval
