"""Graph B deadline after ``ate: true`` (B2/B5): record the dinner, end done(approved).

state.md section 5 "B2·B5 미응답" (#87 R6 request), issue #122.
"""

import logging

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from test_graph_b import BROCCOLI, CROP, INPUT, LATE_INPUT, PLAN, Tools, reply, start

from app.graphs.graph_b import deadline_record
from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, JobNotWaiting

FAILED_CHECK = {"ok": False, "issues": ["too_dark"], "face_detected": False}


def at_photo(tools):
    runner, job = start(tools)
    job = reply(runner, job, {"ate": True}, role="member")
    assert job.pending["kind"] == "submit_plate_image"
    return runner, job


def at_taste(tools, image_id="plate-1"):
    runner, job = at_photo(tools)
    job = reply(runner, job, {"image_id": image_id})
    assert job.pending["kind"] == "confirm_taste"
    return runner, job


def close(runner, job, tools, cleaned=None):
    cleanup = None if cleaned is None else (lambda image_id, crop: cleaned.append((image_id, crop)))
    return runner.close_on_deadline(job.job_id, job.version, tools.save_meal_record, cleanup)


def saved(tools):
    ((record, job_id),) = tools.calls["save"]
    assert job_id == "job-1"
    return record


def test_photo_wait_deadline_records_the_eaten_dinner():
    tools = Tools()
    runner, job = at_photo(tools)
    cleaned: list[str] = []

    done = close(runner, job, tools, cleaned)

    assert (done.status, done.result_status, done.pending) == ("done", "approved", None)
    record = saved(tools)
    assert record["status"] == "confirmed"  # eaten, counted as a recorded dinner
    assert record["tasted_knowingly"] is None  # never counted as a taste
    assert record["vegetable"] == "브로콜리"
    assert record["food_groups"] == ["곡류", "단백질", "채소"]
    assert done.result == {
        "status": "approved",
        "record_key": record["record_key"],
        "revision": 1,
        "meal_status": "confirmed",
        "tasted_knowingly": None,
        "plate_state": None,
        "balance": None,
        "deadline_passed": True,
    }
    assert cleaned == []  # no photo was kept


def test_taste_wait_deadline_keeps_plate_hint_and_cleans_the_photo():
    tools = Tools()
    runner, job = at_taste(tools)
    cleaned: list[str] = []

    done = close(runner, job, tools, cleaned)

    assert (done.status, done.result_status) == ("done", "approved")
    assert saved(tools)["tasted_knowingly"] is None
    assert done.result["plate_state"] == "reduced"
    assert cleaned == [("plate-1", CROP)]  # R6 deletes the original, keeps the crop (#153)


def test_taste_wait_after_skipped_photo_has_nothing_to_clean():
    tools = Tools()
    runner, job = at_taste(tools, image_id=None)
    cleaned: list[str] = []

    close(runner, job, tools, cleaned)

    assert cleaned == []


def test_retake_wait_deadline_records_without_the_rejected_photo():
    tools = Tools(checks=[FAILED_CHECK, FAILED_CHECK])
    runner, job = at_photo(tools)
    job = reply(runner, job, {"image_id": "plate-bad"})
    assert job.pending["kind"] == "submit_plate_image"  # retake asked
    cleaned: list[str] = []

    done = close(runner, job, tools, cleaned)

    assert done.status == "done"
    assert tools.calls["delete"] == ["plate-bad"]  # deleted at B3, not again
    assert cleaned == []


def test_meal_wait_deadline_is_not_closed_here():
    # B1 has no answer yet: R6 expires it (unconfirmed only if no row exists).
    tools = Tools()
    runner, job = start(tools)

    assert close(runner, job, tools) is None
    assert runner._ledger.get("job-1").status == "waiting"
    assert "save" not in tools.calls


def test_answer_claimed_first_wins():
    tools = Tools()
    runner, job = at_taste(tools)
    stale = job
    reply(runner, job, {"tasted_knowingly": True})

    assert close(runner, stale, tools) is None
    assert saved(tools)["tasted_knowingly"] is True  # only the answer was recorded


def test_stale_version_changes_nothing():
    tools = Tools()
    runner, job = at_photo(tools)

    assert runner.close_on_deadline("job-1", job.version - 1, tools.save_meal_record) is None
    assert runner._ledger.get("job-1").status == "waiting"
    assert "save" not in tools.calls


def test_save_failure_leaves_the_job_waiting():
    tools = Tools(save_fails=True)
    runner, job = at_photo(tools)

    with pytest.raises(RuntimeError, match="db down"):
        close(runner, job, tools)

    row = runner._ledger.get("job-1")
    assert (row.status, row.version) == ("waiting", job.version)  # the expiry job retries


def test_cleanup_failure_is_logged_and_the_job_is_done(caplog):
    tools = Tools()
    runner, job = at_taste(tools)

    def broken(image_id, crop):
        raise OSError("s3 down")

    with caplog.at_level(logging.WARNING):
        done = runner.close_on_deadline(job.job_id, job.version, tools.save_meal_record, broken)

    assert done.status == "done"
    assert "cleanup deferred" in caplog.text


def test_late_answer_after_close_is_rejected():
    tools = Tools()
    runner, job = at_taste(tools)
    close(runner, job, tools)

    with pytest.raises(JobNotWaiting):
        reply(runner, job, {"tasted_knowingly": True})
    assert len(tools.calls["save"]) == 1


def test_other_graphs_are_refused():
    graph = build_graph("meal_record", Tools(), checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "dinner_plan", InMemoryJobLedger())

    with pytest.raises(ValueError, match="no deadline record"):
        runner.close_on_deadline("job-1", 1, Tools().save_meal_record)


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        ("confirm_meal", {"ate": True}),
        ("approve_plan", {"ate": True}),
        ("submit_plate_image", {"ate": False}),
        ("confirm_taste", {"ate": None}),
    ],
)
def test_deadline_record_needs_a_b2_or_b5_wait_after_ate_true(kind, values):
    state = {**INPUT, "household_id": "house-1", **values}
    with pytest.raises(ValueError):
        deadline_record(kind, state)


def test_deadline_record_without_challenge_vegetable():
    plan = {**PLAN, "challenge_vegetable": None, "food_groups": []}
    state = {**INPUT, "plan": plan, "household_id": "house-1", "ate": True}

    out = deadline_record("submit_plate_image", state)

    assert out["record"]["vegetable"] is None
    assert out["record"]["food_groups"] == []
    assert out["plate_image_id"] is None


def test_taste_wait_deadline_without_crop_still_cleans_the_photo():
    # Unclear plate (R1 crop null): R6 deletes the original without a calendar image.
    tools = Tools(crop=None)
    runner, job = at_taste(tools)
    cleaned: list = []

    close(runner, job, tools, cleaned)

    assert cleaned == [("plate-1", None)]


def test_deadline_record_drops_a_malformed_crop():
    state = {
        **INPUT,
        "household_id": "house-1",
        "ate": True,
        "image_id": "plate-1",
        "calendar_crop": {"x": 0.9, "y": 0, "width": 0.5, "height": 1},
    }

    out = deadline_record("confirm_taste", state)

    assert (out["plate_image_id"], out["calendar_crop"]) == ("plate-1", None)
    assert deadline_record("submit_plate_image", state)["calendar_crop"] is None


def test_taste_deadline_keeps_a_late_challenge_vegetable():
    # #452/#454: a day the taste was asked keeps ``vegetable`` even when nobody answers.
    tools = Tools(challenge=BROCCOLI)
    runner, job = start(tools, LATE_INPUT)
    job = reply(runner, job, {"ate": True})
    job = reply(runner, job, {"image_id": None})
    assert job.pending["kind"] == "confirm_taste"

    done = close(runner, job, tools)
    assert (done.status, done.result_status) == ("done", "approved")
    record = saved(tools)
    assert (record["status"], record["vegetable"], record["tasted_knowingly"]) == (
        "confirmed",
        "브로콜리",
        None,
    )
