import json
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pymysql.err import OperationalError

from app.db.households.consents import ConsentChoices, ConsentState
from app.graphs.registry import build_graph
from app.graphs.runner import GraphRunner, InMemoryJobLedger, JobForbidden
from app.jobs.worker_claim import ClaimedJob
from app.tools import schedule_vision
from app.tools.images import schedule
from app.tools.images.validation import MAX_IMAGE_BYTES, inspect_image
from app.worker import tools_factory

HOUSEHOLD = uuid4()
SCHEDULE = (
    Path(__file__).resolve().parents[4] / "docs" / "vision" / "t-m02" / "images" / "T-M02.png"
)
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"


@pytest.fixture
def store(monkeypatch):
    calls = Mock()
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "photo-bucket")
    monkeypatch.setattr(schedule, "open_mysql", lambda: nullcontext(calls.connection))
    monkeypatch.setattr(schedule, "begin_schedule_image_deletion", calls.begin)
    monkeypatch.setattr(schedule, "finish_image_deletion", calls.finish)
    monkeypatch.setattr(schedule, "read_stored_schedule_key", calls.lookup)
    return calls


def test_c4_accepts_original_brightness_schedule_from_upload(monkeypatch, store):
    image_id = uuid4()
    jpeg = inspect_image(SCHEDULE.read_bytes(), document=True)
    body = BytesIO(jpeg)
    storage = Mock()
    storage.get_object.return_value = {"Body": body}
    monkeypatch.setattr(schedule, "photo_s3_client", lambda: storage)
    store.lookup.return_value = "fixture/original"

    assert schedule.SchedulePhotoTools(str(HOUSEHOLD)).check(str(image_id)) == {
        "ok": True,
        "issues": [],
    }
    store.lookup.assert_called_once_with(
        store.connection, household_id=HOUSEHOLD, image_id=image_id
    )
    storage.get_object.assert_called_once_with(Bucket="photo-bucket", Key="fixture/original")
    assert body.closed


@pytest.mark.parametrize(
    ("problem", "issue"),
    [
        ("invalid_id", "photo_unavailable"),
        ("missing", "photo_unavailable"),
        ("db_failure", "schedule_unreadable"),
        ("s3_failure", "schedule_unreadable"),
        ("too_large", "image_too_large"),
        ("face", "face_detected"),
    ],
)
def test_c4_handles_unavailable_or_rejected_photos(monkeypatch, store, problem, issue):
    storage = Mock()
    monkeypatch.setattr(schedule, "photo_s3_client", lambda: storage)
    image_id = "not-a-uuid" if problem == "invalid_id" else str(uuid4())
    store.lookup.return_value = None if problem == "missing" else "fixture/original"
    if problem == "db_failure":
        store.lookup.side_effect = OperationalError(2013)
    elif problem == "s3_failure":
        storage.get_object.side_effect = OSError("fixture")
    elif problem == "too_large":
        storage.get_object.return_value = {"Body": BytesIO(b"x" * (MAX_IMAGE_BYTES + 1))}
    elif problem == "face":
        storage.get_object.return_value = {
            "Body": BytesIO((FIXTURES / "plate_with_distant_face.jpg").read_bytes())
        }

    assert schedule.SchedulePhotoTools(str(HOUSEHOLD)).check(image_id) == {
        "ok": False,
        "issues": [issue],
    }
    if problem in {"invalid_id", "missing", "db_failure"}:
        storage.get_object.assert_not_called()


@pytest.fixture
def configured(monkeypatch, tmp_path, store):
    key_file = tmp_path / "vision-key"
    key_file.write_text("fixture-key\n")
    monkeypatch.setenv("ONEEAT_SCHEDULE_VISION_MODEL", "fixture-model")
    monkeypatch.setenv("ONEEAT_SCHEDULE_VISION_POLICY_VERSION", "schedule-v1")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
    store.lookup.return_value = "private-schedule-original"
    store.begin.return_value = store.lookup.return_value
    consent = Mock(return_value=ConsentState(1, ConsentChoices(service_use=True), "schedule-v1"))
    monkeypatch.setattr(schedule, "read_current_consent", consent)
    storage = Mock()
    stored_jpeg = inspect_image(SCHEDULE.read_bytes(), document=True)
    storage.get_object.return_value = {"Body": BytesIO(stored_jpeg)}
    monkeypatch.setattr(schedule, "photo_s3_client", lambda: storage)
    return consent, storage


def test_c5_transcription_stays_unconfirmed_until_parent_answer(monkeypatch, store, configured):
    _, storage = configured
    provider = Mock(
        return_value=json.dumps(
            {
                "period": {"year": 2026, "month": 8},
                "cells": [
                    {
                        "cell_id": "source-cell",
                        "region": "1일 점심",
                        "day": 1,
                        "meal_label": "점심",
                        "menus": None,
                        "status": "needs_review",
                        "reason_codes": ["small_text"],
                    }
                ],
                "image_issues": [],
            }
        )
    )
    monkeypatch.setattr(schedule_vision, "response_text", provider)
    save = Mock(return_value=1)
    monkeypatch.setattr(tools_factory, "save_school_meals", save)
    job_id, image_id = str(uuid4()), str(uuid4())
    inputs = {"source_type": "photo", "source_id": "fixture-daycare"}
    tools = tools_factory.tools_for_job(
        ClaimedJob(job_id, str(HOUSEHOLD), "school_meal", 1, inputs)
    )
    graph = build_graph("school_meal", tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "school_meal", InMemoryJobLedger())
    started = runner.start(job_id, str(HOUSEHOLD), inputs)
    waiting = runner.resume(
        job_id,
        str(HOUSEHOLD),
        "parent",
        started.version,
        {"image_id": image_id},
        actor_id="parent",
    )
    assert waiting.pending["kind"] == "confirm_schedule_cells"
    cell = waiting.pending["cells"][0]
    assert cell["needs_review"] is True and not cell["menus"]
    assert "confirmed_empty" not in cell
    save.assert_not_called()
    storage.delete_object.assert_not_called()
    assert store.lookup.call_count == 2
    provider.assert_called_once()
    payload, _ = provider.call_args.args
    assert not payload["store"] and payload["input"][0]["content"][0]["type"] == "input_image"
    assert provider.call_args.kwargs == {"timeout": 180, "max_bytes": 1024 * 1024}

    answer = {
        "period": waiting.pending["period"],
        "cells": [
            {
                "cell_id": cell["cell_id"],
                "date": cell["date"],
                "meal": cell["meal"],
                "menus": [{"name": "부모가 확인한 메뉴", "allergy_numbers": None}],
            }
        ],
        "ranges": [],
    }
    with pytest.raises(JobForbidden):
        runner.resume(job_id, str(HOUSEHOLD), "member", waiting.version, answer, actor_id="member")
    done = runner.resume(
        job_id, str(HOUSEHOLD), "parent", waiting.version, answer, actor_id="parent"
    )
    assert done.result["saved_count"] == 1
    assert save.call_args.args[1][0]["items"][0]["allergy_numbers"] is None
    assert save.call_args.kwargs["cleanup_image_ids"] == [image_id]
    storage.delete_object.assert_not_called()
    store.finish.assert_not_called()


@pytest.mark.parametrize("revoked", [False, True])
def test_c5_stops_when_recheck_loses_consent_or_photo(monkeypatch, store, configured, revoked):
    consent, _ = configured
    provider = Mock(return_value="invalid json")
    monkeypatch.setattr(schedule_vision, "response_text", provider)
    tools = schedule.SchedulePhotoTools(str(HOUSEHOLD))
    image_id = str(uuid4())
    assert tools.check(image_id)["ok"]
    if revoked:
        consent.side_effect = [
            consent.return_value,
            ConsentState(2, ConsentChoices(), "schedule-v1"),
        ]
    else:
        store.lookup.side_effect = [store.lookup.return_value, None]
    with pytest.raises(ValueError, match="unavailable"):
        tools.recognize(image_id)
    provider.assert_called_once()
    with pytest.raises(ValueError, match="required checks"):
        tools.recognize(image_id)


def test_c5_unconfigured_vision_still_cleans_terminal_photos(monkeypatch, store, configured):
    _, storage = configured
    monkeypatch.delenv("ONEEAT_SCHEDULE_VISION_POLICY_VERSION")
    provider = Mock()
    enqueue = Mock()
    monkeypatch.setattr(tools_factory, "enqueue_schedule_photo_cleanup", enqueue)
    monkeypatch.setattr(schedule_vision, "response_text", provider)
    storage.get_object.side_effect = lambda **_: {"Body": BytesIO(b"fixture")}
    monkeypatch.setattr(schedule, "inspect_image", lambda *_args, **_kwargs: b"checked-jpeg")

    job_id = str(uuid4())
    inputs = {"source_type": "photo", "source_id": "fixture-daycare"}
    tools = tools_factory.tools_for_job(
        ClaimedJob(job_id, str(HOUSEHOLD), "school_meal", 1, inputs)
    )
    graph = build_graph("school_meal", tools, checkpointer=InMemorySaver())
    runner = GraphRunner(graph, "school_meal", InMemoryJobLedger())
    job = runner.start(job_id, str(HOUSEHOLD), inputs)
    image_ids = [uuid4() for _ in range(3)]
    for image_id in image_ids:
        job = runner.resume(
            job_id,
            str(HOUSEHOLD),
            "parent",
            job.version,
            {"image_id": str(image_id)},
            actor_id="parent",
        )

    assert job.result["reason"] == "schedule_unreadable"
    provider.assert_not_called()
    enqueue.assert_called_once_with(job_id, str(HOUSEHOLD), [str(image) for image in image_ids])
    storage.delete_object.assert_not_called()
    store.finish.assert_not_called()


def test_runtime_schedule_prompt_matches_reviewed_r1_contract():
    source = (SCHEDULE.parents[2] / "meal_plan_vision.md").read_text(encoding="utf-8")
    section = source.split("## 입력과 프롬프트", 1)[1].split("## JSON 정답 예시", 1)[0].strip()
    assert schedule_vision.PROMPT == section


def delete(image_id, s3, bucket="photo-bucket"):
    return schedule.delete_schedule_image(image_id, household_id=HOUSEHOLD, s3=s3, bucket=bucket)


def test_deletes_the_original_then_marks_it_deleted(store):
    image_id = str(uuid4())
    store.begin.return_value = "images/h/meal_schedule/x/original"
    s3 = Mock()

    # Graph C checks `.get("deleted") is True` on this shape.
    assert delete(image_id, s3) == {"deleted": True}

    store.begin.assert_called_once()
    assert store.begin.call_args.kwargs["household_id"] == HOUSEHOLD
    s3.delete_object.assert_called_once_with(
        Bucket="photo-bucket", Key="images/h/meal_schedule/x/original"
    )
    store.finish.assert_called_once()


def test_already_deleted_image_skips_s3_and_still_reports_deleted(store):
    store.begin.return_value = None
    s3 = Mock()

    assert delete(str(uuid4()), s3) == {"deleted": True}

    s3.delete_object.assert_not_called()
    store.finish.assert_not_called()


def test_s3_failure_leaves_the_image_for_a_retry(store):
    store.begin.return_value = "images/h/meal_schedule/x/original"
    s3 = Mock()
    s3.delete_object.side_effect = OSError("s3 down")

    with pytest.raises(OSError):
        delete(str(uuid4()), s3)

    store.finish.assert_not_called()


@pytest.mark.parametrize(("image_id", "bucket"), [("not-a-uuid", "photo-bucket"), (None, " ")])
def test_rejects_bad_input_before_touching_storage(store, image_id, bucket):
    with pytest.raises(ValueError):
        delete(image_id or str(uuid4()), Mock(), bucket=bucket)

    store.begin.assert_not_called()
