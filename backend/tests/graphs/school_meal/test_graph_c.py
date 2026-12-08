"""Graph C through the registered builder, the runner, and the R3 converters."""

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, InvalidAnswer, JobForbidden
from app.planning.school_meal import MEAL_LABELS

SOURCE = "neis:office:school"
NEIS = {"source_type": "neis", "source_id": SOURCE, "start": "2026-11-01", "end": "2026-11-30"}
PHOTO = {"source_type": "photo", "source_id": "daycare"}


class Tools:
    status = "ok"
    quality = True
    save_fails = False
    applied_count = ...  # Ellipsis: return len(rows); any other value is returned as is

    def __init__(self):
        self.saved = []
        self.queued = []
        self.queue_error = None
        self.vision_calls = []
        self.vision = {
            "period": {"year": 2026, "month": 11},
            "cells": [
                {
                    "cell_id": "readable",
                    "day": 18,
                    "meal_label": "점심",
                    "menus": [{"name": "rice", "allergy_marking_raw": "⑤"}],
                    "status": "read",
                    "reason_codes": [],
                }
            ],
            "image_issues": [{"reason_code": "cropped", "region": "bottom"}],
        }

    def fetch_neis_meals(self, source_id, start, end):
        return {
            "status": self.status,
            "rows": [
                {
                    "source_id": source_id,
                    "date": "2026-11-18",
                    "meal": "lunch",
                    "items": [{"menu": "rice", "allergy_numbers": None}],
                }
            ],
        }

    def check_schedule_quality(self, image_id):
        return {"ok": self.quality, "issues": ["blur"] if not self.quality else []}

    def recognize_schedule(self, image_id):
        self.vision_calls.append(image_id)
        return self.vision

    def save_school_meals(self, source_id, rows, job_id, *, cleanup_image_ids=None):
        if self.save_fails:
            raise OSError("store unavailable")
        self.saved.append((source_id, rows, job_id))
        self.queued.extend(cleanup_image_ids or [])
        return len(rows) if self.applied_count is ... else self.applied_count

    def enqueue_schedule_photo_cleanup(self, image_ids):
        if self.queue_error:
            raise self.queue_error
        self.queued.extend(image_ids)


def setup_job():
    tools = Tools()
    ledger = InMemoryJobLedger()
    graph = build_graph("school_meal", tools, checkpointer=InMemorySaver())
    return tools, ledger, GraphRunner(graph, "school_meal", ledger)


def answer(runner, job, payload):
    return runner.resume(job.job_id, "home", "parent", job.version, payload, actor_id="parent-1")


def confirmation(job, *, ranges=(), numbers=None):
    cell = job.pending["cells"][0]
    return {
        "period": job.pending["period"],
        "cells": [
            {
                "cell_id": cell["cell_id"],
                "date": cell["date"],
                "meal": cell["meal"],
                "menus": [{"name": "rice", "allergy_numbers": numbers}],
            }
        ],
        "ranges": list(ranges),
    }


def test_neis_requires_parent_before_saving_once_and_preserves_unknown_numbers():
    tools, _, runner = setup_job()
    job = runner.start("job", "home", NEIS)
    assert job.pending["kind"] == "confirm_schedule_cells"
    assert tools.saved == []
    payload = confirmation(job, numbers=[5])
    with pytest.raises(JobForbidden):
        runner.resume("job", "home", "member", job.version, payload)
    saved = answer(runner, job, payload)
    assert saved.result_status == "approved"
    source_id, rows, job_id = tools.saved[0]
    assert (source_id, job_id) == (SOURCE, "job")
    assert rows[0]["confirmed"] is True
    assert rows[0]["items"][0]["allergy_numbers"] is None
    runner.start("job", "home", NEIS)
    assert len(tools.saved) == 1


@pytest.mark.parametrize("lookup_status", ["cached", "unavailable"])
def test_neis_fallback_does_not_write(lookup_status):
    tools, _, runner = setup_job()
    tools.status = lookup_status
    job = runner.start("job", "home", NEIS)
    assert job.result["lookup_status"] == lookup_status
    assert tools.saved == []


def test_neis_empty_success_finishes_as_no_data_without_saving(monkeypatch):
    tools, _, runner = setup_job()
    monkeypatch.setattr(tools, "fetch_neis_meals", lambda *_: {"status": "ok", "rows": []})

    job = runner.start("job", "home", NEIS)

    assert (job.status, job.result_status) == ("done", "approved")
    assert job.pending is None
    assert job.result == {"status": "approved", "lookup_status": "no_data"}
    assert tools.saved == []


def test_submitted_photo_goes_directly_to_parent_confirmation():
    tools, _, runner = setup_job()
    tools.vision["image_issues"] = []
    job = runner.start("job", "home", {**PHOTO, "image_id": "uploaded"})

    assert job.pending["kind"] == "confirm_schedule_cells"
    assert tools.vision_calls == ["uploaded"]
    assert tools.saved == tools.queued == []

    result = answer(runner, job, confirmation(job))

    assert result.result_status == "approved"
    assert result.result["saved_count"] == 1
    assert tools.queued == ["uploaded"]


def test_rejected_initial_photo_keeps_existing_retake_flow():
    tools, _, runner = setup_job()
    tools.quality = False
    job = runner.start("job", "home", {**PHOTO, "image_id": "uploaded"})

    assert job.pending["kind"] == "submit_schedule_image"
    assert job.pending["issues"] == ["blur"]
    assert tools.vision_calls == tools.saved == []


@pytest.mark.parametrize("existing_checkpoint", [False, True])
def test_photo_confirmation_saves_distinct_meals(monkeypatch, existing_checkpoint):
    tools, _, runner = setup_job()
    lunch = tools.vision["cells"][0]
    tools.vision["cells"].extend(
        [
            {**lunch, "cell_id": "dinner", "meal_label": "저녁"},
            {**lunch, "cell_id": "snack", "meal_label": "간식"},
        ]
    )
    tools.vision["image_issues"] = []

    with monkeypatch.context() as previous:
        if existing_checkpoint:
            previous.delitem(MEAL_LABELS, "저녁")
            previous.delitem(MEAL_LABELS, "간식")
        job = answer(runner, runner.start("job", "home", PHOTO), {"image_id": "img"})

    meals = ["lunch", "dinner", "snack"]
    assert [cell["meal"] for cell in job.pending["cells"]] == (
        ["lunch", None, None] if existing_checkpoint else meals
    )
    assert tools.saved == tools.queued == []
    payload = {
        "period": job.pending["period"],
        "cells": [
            {
                "cell_id": cell["cell_id"],
                "date": cell["date"],
                "meal": meal,
                "menus": [{"name": "rice", "allergy_numbers": None}],
            }
            for cell, meal in zip(job.pending["cells"], meals, strict=True)
        ],
        "ranges": [],
    }
    result = answer(runner, job, payload)

    assert result.result_status == "approved"
    assert result.result["saved_count"] == 3
    assert [row["meal"] for row in tools.saved[0][1]] == meals
    assert tools.vision_calls == ["img"]
    assert tools.queued == ["img"]


@pytest.mark.parametrize("applied_count", [0, 1, 2])
def test_c7_reports_applied_rows_and_cleans_photo(applied_count):
    tools, _, runner = setup_job()
    tools.applied_count = applied_count
    tools.vision["cells"].append({**tools.vision["cells"][0], "cell_id": "next-day", "day": 19})
    job = answer(runner, runner.start("job", "home", PHOTO), {"image_id": "img"})
    issue_id = job.pending["image_issues"][0]["issue_id"]
    payload = confirmation(job, ranges=[{"issue_id": issue_id, "resolved": True}])
    second = job.pending["cells"][1]
    payload["cells"].append(
        {**payload["cells"][0], "cell_id": second["cell_id"], "date": second["date"]}
    )

    result = answer(runner, job, payload)

    assert result.result_status == "approved"
    assert len(tools.saved[0][1]) == 2
    assert result.result["saved_count"] == applied_count
    assert tools.queued == ["img"]


def test_neis_empty_menu_requires_explicit_parent_confirmation():
    tools, _, runner = setup_job()
    job = runner.start("job", "home", NEIS)
    payload = confirmation(job)
    payload["cells"][0]["menus"] = []
    with pytest.raises(InvalidAnswer, match="cell needs menus or confirmed_empty"):
        answer(runner, job, payload)
    payload["cells"][0]["confirmed_empty"] = True
    result = answer(runner, job, payload)
    assert result.result_status == "approved"
    assert tools.saved[0][1][0]["confirmed_empty"] is True


def test_photo_with_unanswered_cropped_range_is_not_saved():
    tools, _, runner = setup_job()
    job = answer(runner, runner.start("job", "home", PHOTO), {"image_id": "img"})
    assert job.pending["kind"] == "confirm_schedule_cells"
    issue_id = job.pending["image_issues"][0]["issue_id"]
    repeated = [{"issue_id": issue_id, "resolved": True}] * 2
    with pytest.raises(InvalidAnswer, match="duplicate issue_id"):
        answer(runner, job, confirmation(job, ranges=repeated))
    result = answer(runner, job, confirmation(job))
    assert result.result["reason"] == "needs_confirmation"
    assert result.result["retained_image_ids"] == ["img"]
    assert tools.queued == []
    assert tools.saved == []


def test_photo_retake_and_save_queues_all_images():
    tools, _, runner = setup_job()
    tools.quality = False
    job = answer(runner, runner.start("job", "home", PHOTO), {"image_id": "retry"})
    assert job.pending["kind"] == "submit_schedule_image"
    assert tools.vision_calls == []
    tools.quality = True
    job = answer(runner, job, {"image_id": "good"})
    issue_id = job.pending["image_issues"][0]["issue_id"]
    result = answer(
        runner,
        job,
        confirmation(job, ranges=[{"issue_id": issue_id, "resolved": True}], numbers=[5]),
    )
    assert result.result_status == "approved"
    assert result.result["cleanup_pending_image_ids"] == ["retry", "good"]
    assert result.result["cleanup_status"] == "queued"
    assert tools.queued == ["retry", "good"]
    assert tools.saved[0][1][0]["items"][0]["allergy_numbers"] is None


@pytest.mark.parametrize("queue_fails", [False, True])
def test_terminal_unreadable_reports_cleanup_after_two_retakes(queue_fails):
    tools, _, runner = setup_job()
    if queue_fails:
        tools.queue_error = OSError("database unavailable")
    tools.vision = {"malformed": True}
    job = runner.start("job", "home", PHOTO)
    for image_id in ("first", "second", "third"):
        assert job.pending["kind"] == "submit_schedule_image"
        job = answer(runner, job, {"image_id": image_id})
    assert job.result["reason"] == "schedule_unreadable"
    assert job.status == "done"
    assert job.result["cleanup_status"] == ("deferred" if queue_fails else "queued")
    assert job.result["cleanup_pending_image_ids"] == ["first", "second", "third"]
    assert tools.queued == ([] if queue_fails else ["first", "second", "third"])
    assert tools.saved == []


def test_store_failure_keeps_original_image():
    tools, ledger, runner = setup_job()
    tools.save_fails = True
    job = answer(runner, runner.start("job", "home", PHOTO), {"image_id": "img"})
    issue_id = job.pending["image_issues"][0]["issue_id"]
    with pytest.raises(OSError):
        answer(runner, job, confirmation(job, ranges=[{"issue_id": issue_id, "resolved": True}]))
    assert ledger.get("job").status == "failed"
    assert tools.queued == []


@pytest.mark.parametrize("bad_count", [None, True, False, -1, 2, 1.0, "1"])
def test_c7_rejects_a_save_result_that_is_not_an_applied_row_count(bad_count):
    # The save Tool must return 0..len(rows) as an int (#100, R6 #165). Anything
    # else fails the job instead of reporting a wrong count to the screen.
    tools, ledger, runner = setup_job()
    tools.applied_count = bad_count
    job = runner.start("job", "home", NEIS)
    payload = confirmation(job)

    with pytest.raises(ValueError, match="number of applied rows"):
        answer(runner, job, payload)

    assert len(tools.saved[0][1]) == 1  # one row asked: 2 is out of range
    assert ledger.get("job").status == "failed"


def test_c7_zero_applied_rows_is_still_approved():
    # A newer confirmation already stored: nothing changed, but not a failure.
    tools, _, runner = setup_job()
    tools.applied_count = 0
    job = runner.start("job", "home", NEIS)

    result = answer(runner, job, confirmation(job))

    assert (result.status, result.result_status) == ("done", "approved")
    assert result.result["saved_count"] == 0
