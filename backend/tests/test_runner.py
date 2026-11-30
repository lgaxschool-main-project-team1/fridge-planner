"""GraphRunner and the in-memory job ledger, independent of any real graph.

Moved from the removed legacy ``test_dinner_plan_graph.py``. A stub graph waits
once at a chosen confirmation kind and then finishes, so these tests cover the
runner rules (status flow, versions, roles, answer shapes, expiry, races) and
keep passing when graph A-D change.
"""

import threading
from dataclasses import replace
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.graphs.runner import (
    ALLOWED_ROLES,
    GraphRunner,
    InMemoryJobLedger,
    InvalidAnswer,
    JobForbidden,
    JobNotWaiting,
    StaleVersion,
)

HOUSEHOLD = "house-1"

# A pending payload and a valid parent answer for every confirmation kind.
WAIT_POINTS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "choose_menu": (
        {"options": [{"candidate_id": "C001"}], "cannot_cook_option": True},
        {"candidate_id": "C001"},
    ),
    "submit_fridge_image": ({"target": "fridge", "required": []}, {"image_id": "img-1"}),
    "confirm_ingredients": (
        {"final": False, "items": [{"ingredient_id": "tofu"}]},
        {"items": [{"ingredient_id": "tofu", "present": True}]},
    ),
    "choose_alternative": ({"options": [{"id": "menu:C002"}]}, {"option_id": "menu:C002"}),
    "resolve_ingredients": (
        {"items": [{"ingredient_id": "soy_sauce", "allowed": ["label_checked_ok", "exclude"]}]},
        {
            "items": [
                {
                    "ingredient_id": "soy_sauce",
                    "resolution": "label_checked_ok",
                    "basis": "product_label",
                    "product_id": "prod-1",
                    "proof_id": "proof-1",
                }
            ]
        },
    ),
    "approve_plan": ({"plan": {}}, {"approved": True}),
    "submit_schedule_image": ({"issues": []}, {"image_id": "img-1"}),
    "confirm_schedule_cells": (
        {
            "source_type": "photo",
            "source_id": "daycare",
            "cells": [],
            "image_issues": [],
            "standard_numbers_confirmed": False,
        },
        {"period": {"year": 2026, "month": 11}, "cells": [], "ranges": []},
    ),
    "confirm_meal": ({"menu": {"name": "두부 조림"}}, {"ate": True}),
    "submit_plate_image": ({"optional": True, "issues": []}, {"image_id": "plate-1"}),
    "confirm_taste": ({"vegetable": "브로콜리", "plate_state": None}, {"tasted_knowingly": True}),
}


class StubState(TypedDict, total=False):
    job_id: str
    graph: str
    household_id: str
    result: dict[str, Any] | None
    answer: dict[str, Any] | None


def stub_graph(kind: str = "approve_plan", calls: dict[str, int] | None = None):
    """START -> wait once at ``kind`` -> done(approved/rejected)."""
    calls = calls if calls is not None else {}
    payload, _ = WAIT_POINTS[kind]

    def wait(state: StubState) -> dict:
        calls["wait"] = calls.get("wait", 0) + 1
        answer = interrupt({"kind": kind, **payload})
        return {"answer": answer}

    def finish(state: StubState) -> dict:
        calls["finish"] = calls.get("finish", 0) + 1
        approved = (state.get("answer") or {}).get("approved", True)
        return {"result": {"status": "approved" if approved else "rejected"}}

    builder = StateGraph(StubState)
    builder.add_node("wait", wait)
    builder.add_node("finish", finish)
    builder.add_edge(START, "wait")
    builder.add_edge("wait", "finish")
    builder.add_edge("finish", END)
    return builder.compile(checkpointer=InMemorySaver())


def make_runner(kind="approve_plan", ledger=None, calls=None) -> GraphRunner:
    return GraphRunner(stub_graph(kind, calls), "dinner_plan", ledger or InMemoryJobLedger())


def answer(runner, job, value, role="parent", *, actor_id="test-user"):
    return runner.resume(job.job_id, HOUSEHOLD, role, job.version, value, actor_id=actor_id)


def test_every_allowed_kind_has_a_test_wait_point():
    # A new confirmation kind must get a stub entry here, not be skipped silently.
    assert set(WAIT_POINTS) == set(ALLOWED_ROLES)


MEMBER_KINDS = {"confirm_meal", "submit_plate_image"}  # graph B, R2 for R5 (#87)


def test_member_may_answer_only_meal_check_and_plate_photo():
    assert {kind for kind, roles in ALLOWED_ROLES.items() if "member" in roles} == MEMBER_KINDS


@pytest.mark.parametrize("kind", sorted(MEMBER_KINDS))
def test_member_answers_meal_check_and_plate_photo(kind):
    runner = make_runner(kind)
    job = runner.start("job-1", HOUSEHOLD)
    _, valid = WAIT_POINTS[kind]
    assert answer(runner, job, valid, role="member").accepted_by["role"] == "member"


@pytest.mark.parametrize(
    ("kind", "bad"),
    [
        ("confirm_meal", {"ate": "yes"}),
        ("confirm_meal", {"ate": None}),
        ("confirm_taste", {"tasted_knowingly": 1}),
        ("confirm_taste", {}),
        ("submit_plate_image", {"image_id": ""}),
        ("submit_plate_image", {}),
    ],
)
def test_graph_b_answers_are_checked_before_the_claim(kind, bad):
    runner = make_runner(kind)
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer):
        answer(runner, job, bad)
    _, valid = WAIT_POINTS[kind]
    assert answer(runner, job, valid).version > job.version


def test_plate_photo_can_be_skipped_with_null():
    runner = make_runner("submit_plate_image")
    job = runner.start("job-1", HOUSEHOLD)
    assert answer(runner, job, {"image_id": None}).status == "done"


@pytest.mark.parametrize("kind", sorted(set(ALLOWED_ROLES) - MEMBER_KINDS))
def test_member_cannot_answer_until_rights_are_agreed(kind):
    runner = make_runner(kind)
    job = runner.start("job-1", HOUSEHOLD)
    _, valid = WAIT_POINTS[kind]
    with pytest.raises(JobForbidden):
        answer(runner, job, valid, role="member")
    # Rejected before the claim, so the parent can answer at the same version.
    after = answer(runner, job, valid)
    assert after.version > job.version
    assert after.accepted_by["role"] == "parent"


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
    runner = make_runner(ledger=ledger)
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": True})
    assert ledger.statuses == ["queued", "running", "waiting", "resuming", "running", "done"]
    assert (job.status, job.result_status) == ("done", "approved")


def test_parent_rejection_is_recorded():
    runner = make_runner()
    job = answer(runner, runner.start("job-1", HOUSEHOLD), {"approved": False})
    assert (job.status, job.result_status) == ("done", "rejected")


def test_stale_version_and_duplicate_answers_are_rejected():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    old_version = job.version
    answer(runner, job, {"approved": True})
    with pytest.raises(JobNotWaiting):
        runner.resume("job-1", HOUSEHOLD, "parent", old_version, {"approved": True})


def test_stale_version_while_waiting_is_rejected():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(StaleVersion):
        runner.resume("job-1", HOUSEHOLD, "parent", job.version - 1, {"approved": True})


def test_other_household_member_and_bad_shape_cannot_approve():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(JobForbidden):
        runner.resume("job-1", "house-2", "parent", job.version, {"approved": True})
    with pytest.raises(JobForbidden):
        answer(runner, job, {"approved": True}, role="member")
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"approved": "yes"})
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"approved": True, "confirmed_by": {"role": "parent"}})
    assert runner._ledger.get("job-1").status == "waiting"


def test_start_is_idempotent():
    calls: dict[str, int] = {}
    runner = make_runner(calls=calls)
    first = runner.start("job-1", HOUSEHOLD)
    second = runner.start("job-1", HOUSEHOLD)
    assert first == second
    assert calls["wait"] == 1


def test_start_input_cannot_override_identity_fields():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD, {"household_id": "house-2", "job_id": "spoofed"})
    assert (job.job_id, job.household_id) == ("job-1", HOUSEHOLD)


def test_returned_records_do_not_share_ledger_data():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    job.pending["kind"] = "edited-by-screen"
    assert runner._ledger.get("job-1").pending["kind"] == "approve_plan"


def test_concurrent_start_runs_graph_once():
    calls: dict[str, int] = {}
    runner = make_runner(calls=calls)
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
    assert calls["wait"] == 1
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
    calls: dict[str, int] = {}
    ledger = RacingLedger()
    runner = make_runner("submit_fridge_image", ledger=ledger, calls=calls)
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
    assert calls["finish"] == 1


@pytest.mark.parametrize("bad", [None, "", "   ", 123])
def test_invalid_image_id_keeps_waiting_version(bad):
    runner = make_runner("submit_fridge_image")
    job = runner.start("job-1", HOUSEHOLD)
    with pytest.raises(InvalidAnswer):
        answer(runner, job, {"image_id": bad})
    assert runner._ledger.get("job-1").version == job.version
    assert answer(runner, job, {"image_id": "img-1"}).status == "done"


def test_expired_job_cannot_be_resumed():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    expired = runner._ledger.expire("job-1", job.version)
    assert expired.status == "expired"
    with pytest.raises(JobNotWaiting):
        runner.resume("job-1", HOUSEHOLD, "parent", expired.version, {"approved": True})


def test_only_waiting_or_resuming_jobs_expire():
    runner = make_runner()
    job = answer(runner, runner.start("job-1", HOUSEHOLD), {"approved": True})
    assert runner._ledger.expire("job-1", job.version) is None
    assert runner._ledger.get("job-1").status == "done"


def test_worker_cannot_overwrite_expired_job():
    runner = make_runner()
    job = runner.start("job-1", HOUSEHOLD)
    runner._ledger.expire("job-1", job.version)
    finished = replace(job, status="done", version=job.version + 1)
    with pytest.raises(StaleVersion):
        runner._ledger.update_if(finished, "waiting", job.version)
    assert runner._ledger.get("job-1").status == "expired"


def test_graph_error_marks_job_failed():
    def boom(state: StubState) -> dict:
        raise RuntimeError("tool down")

    builder = StateGraph(StubState)
    builder.add_node("boom", boom)
    builder.add_edge(START, "boom")
    builder.add_edge("boom", END)
    runner = GraphRunner(
        builder.compile(checkpointer=InMemorySaver()), "dinner_plan", InMemoryJobLedger()
    )
    with pytest.raises(RuntimeError):
        runner.start("job-1", HOUSEHOLD)
    stored = runner._ledger.get("job-1")
    assert (stored.status, stored.error) == ("failed", "RuntimeError")


@pytest.mark.parametrize("actor_id", [None, "", "  "])
def test_ingredient_confirmation_requires_confirmer_id(actor_id):
    runner = make_runner("confirm_ingredients")
    job = runner.start("job-1", HOUSEHOLD)
    _, valid = WAIT_POINTS["confirm_ingredients"]
    with pytest.raises(InvalidAnswer, match="confirmer ID"):
        answer(runner, job, valid, actor_id=actor_id)


def test_accepted_answer_records_who_and_when():
    runner = GraphRunner(
        stub_graph(), "dinner_plan", InMemoryJobLedger(), clock=lambda: "2026-11-26T00:00:00+00:00"
    )
    job = runner.start("job-1", HOUSEHOLD)
    job = answer(runner, job, {"approved": True}, actor_id="parent-7")
    assert job.accepted_by == {"role": "parent", "id": "parent-7"}
    assert job.accepted_at == "2026-11-26T00:00:00+00:00"
