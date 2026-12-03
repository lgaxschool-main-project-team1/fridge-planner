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
from app.graphs.graph_b import build_graph_b
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.jobs.worker_claim import ClaimedJob
from app.tools import plate_vision
from app.tools.errors import VisionUnavailable
from app.tools.images import plate_photo
from app.tools.images.plate import CalendarCrop
from app.tools.images.validation import ImageInspectionUnavailable
from app.worker import tools_factory

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "image_validation"
CROP = {"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8}
RESULT = {
    "remaining_state": "indeterminate",
    "reason_code": "no_baseline",
    "evidence": "접시가 보임",
    "calendar_crop": CROP,
}


@pytest.fixture
def photo_store(monkeypatch, tmp_path):
    key_file = tmp_path / "vision_key"
    key_file.write_text("fixture-key\n")
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_KEY_FILE", str(key_file))
    monkeypatch.setenv("ONEEAT_FRIDGE_VISION_MODEL", "fixture-model")
    monkeypatch.setenv("ONEEAT_PLATE_VISION_POLICY_VERSION", "plate-v1")
    monkeypatch.setenv("ONEEAT_PHOTO_BUCKET", "fixture-bucket")

    connection = Mock()
    lookup = Mock(return_value="fixture-original")
    consent = Mock(return_value=ConsentState(1, ConsentChoices(service_use=True), "plate-v1"))
    s3 = Mock()
    provider = Mock(return_value=json.dumps(RESULT))
    monkeypatch.setattr(plate_photo, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(plate_photo, "read_stored_plate_key", lookup)
    monkeypatch.setattr(plate_photo, "read_current_consent", consent)
    monkeypatch.setattr(plate_photo, "photo_s3_client", lambda: s3)
    monkeypatch.setattr(plate_vision, "response_text", provider)
    return connection, lookup, consent, s3, provider


@pytest.mark.parametrize(
    ("face", "failure"),
    [
        (False, None),
        (False, "finalize"),
        (False, "disabled"),
        (True, None),
        (True, "finalize"),
        (True, "enqueue"),
        (True, "db"),
        (True, "s3"),
        (True, "opencv"),
    ],
)
def test_worker_graph_b_only_sends_the_face_free_sample(monkeypatch, photo_store, face, failure):
    connection, lookup, consent, s3, provider = photo_store
    filename = "plate_with_distant_face.jpg" if face else "plate_without_face.jpg"
    body = BytesIO((FIXTURES / filename).read_bytes())
    s3.get_object.return_value = {"Body": body}
    if failure == "disabled":
        monkeypatch.delenv("ONEEAT_PLATE_VISION_POLICY_VERSION")
    elif failure == "db":
        lookup.side_effect = OperationalError(2013)
    elif failure == "s3":
        s3.get_object.side_effect = OSError("fixture download failure")
    elif failure == "opencv":
        monkeypatch.setattr(
            plate_photo, "inspect_image", Mock(side_effect=ImageInspectionUnavailable)
        )
    events = []

    def finalize_photo(*args, **kwargs):
        events.append("finalize")
        if failure == "finalize":
            raise OSError("fixture S3 outage")

    finalize = Mock(side_effect=finalize_photo)

    def enqueue_photo(*args, **kwargs):
        events.append("enqueue")
        if failure == "enqueue":
            raise OperationalError(2013)
        return True

    enqueue = Mock(side_effect=enqueue_photo)
    monkeypatch.setattr(plate_photo, "finalize_plate_image", finalize)
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(tools_factory, "enqueue_meal_photo_cleanup", enqueue)

    def save(record, job_id, *, photo_cleanup=None):
        events.append("save")
        expected = {}
        if not face:
            expected[image_id] = None if failure == "disabled" else CROP
        elif failure == "enqueue":
            expected[image_id] = None
        assert photo_cleanup == expected
        return {**record, "revision": 1}

    monkeypatch.setattr(tools_factory, "save_meal_record", save)
    monkeypatch.setattr(tools_factory.MealRecordTools, "refresh_balance", lambda *args: {})
    hid, job_id, image_id = (str(uuid4()) for _ in range(3))
    inputs = {
        "child_id": str(uuid4()),
        "meal_date": "2026-12-03",
        "plan": {
            "status": "approved",
            "plan_id": str(uuid4()),
            "menu": {"name": "내부 메뉴명"},
            "challenge_vegetable": "브로콜리",
            "food_groups": [],
        },
    }
    tools = tools_factory.tools_for_job(ClaimedJob(job_id, hid, "meal_record", 1, inputs))
    runner = GraphRunner(
        build_graph_b(tools, checkpointer=InMemorySaver()), "meal_record", InMemoryJobLedger()
    )
    job = runner.start(job_id, hid, inputs)
    job = runner.resume(job_id, hid, "member", job.version, {"ate": True}, actor_id="adult")
    job = runner.resume(
        job_id, hid, "member", job.version, {"image_id": image_id}, actor_id="adult"
    )
    assert body.closed == (failure not in {"db", "s3"})
    assert str(lookup.call_args.kwargs["household_id"]) == hid
    assert str(lookup.call_args.kwargs["image_id"]) == image_id
    assert lookup.call_args.args == (connection,)

    if face:
        assert job.pending["kind"] == "submit_plate_image"
        expected_issue = "check_failed" if failure in {"db", "s3", "opencv"} else "face_detected"
        assert job.pending["issues"] == [expected_issue]
        provider.assert_not_called()
        consent.assert_not_called()
        enqueue.assert_called_once_with(
            connection.cursor(), job_id=job_id, household_id=hid, image_id=image_id, crop=None
        )
        if failure == "enqueue":
            finalize.assert_not_called()
            job = runner.resume(
                job_id, hid, "member", job.version, {"image_id": None}, actor_id="adult"
            )
            assert job.pending["kind"] == "confirm_taste"
            job = runner.resume(
                job_id, hid, "parent", job.version, {"tasted_knowingly": False}, actor_id="parent"
            )
            assert job.status == "done"
            assert events == ["enqueue", "save"]
        else:
            assert finalize.call_args.kwargs["crop"] is None
            assert events == ["enqueue", "finalize"]
    else:
        assert job.pending == {
            "kind": "confirm_taste",
            "vegetable": "브로콜리",
            "plate_state": "indeterminate",
        }
        if failure == "disabled":
            provider.assert_not_called()
            consent.assert_not_called()
            assert lookup.call_count == 1
        else:
            assert lookup.call_count == 2
            provider.assert_called_once()
            payload, _ = provider.call_args.args
            assert payload["store"] is False
            assert json.loads(payload["input"][0]["content"][0]["text"]) == {
                "challenge_vegetable": "브로콜리"
            }
        assert not finalize.called
        job = runner.resume(
            job_id, hid, "parent", job.version, {"tasted_knowingly": False}, actor_id="parent"
        )
        assert job.status == "done"
        assert job.result["tasted_knowingly"] is False
        expected_crop = None if failure == "disabled" else CalendarCrop(**CROP)
        assert finalize.call_args.kwargs["crop"] == expected_crop
        enqueue.assert_not_called()
        assert events == ["save", "finalize"]


@pytest.mark.parametrize("problem", ["missing", "wrong_version", "withdrawn", "deleted"])
def test_vision_requires_current_consent_and_same_stored_image(photo_store, problem):
    _, lookup, consent, s3, provider = photo_store
    tools = plate_photo.PlatePhotoTools(str(uuid4()), None)
    image_id = str(uuid4())
    if problem == "missing":
        lookup.return_value = None
        with pytest.raises(PermissionError):
            tools.check_plate_photo(image_id)
        s3.get_object.assert_not_called()
        with pytest.raises(PermissionError):
            tools.require_rejected(image_id)
    else:
        s3.get_object.return_value = {
            "Body": BytesIO((FIXTURES / "plate_without_face.jpg").read_bytes())
        }
        assert tools.check_plate_photo(image_id)["ok"]
        if problem == "deleted":
            lookup.return_value = None
        else:
            consent.return_value = ConsentState(
                2, ConsentChoices(service_use=problem == "wrong_version"), "new-version"
            )
    with pytest.raises(VisionUnavailable):
        tools.read_plate_state(image_id)
    provider.assert_not_called()


@pytest.mark.parametrize(
    "updates",
    [
        {"remaining_state": "almost_none", "reason_code": None},
        {"reason_code": None},
        {"calendar_crop": {**CROP, "x": 0.7}},
        {"calendar_crop": {**CROP, "x": True}},
        {"reason_code": "multiple_plates"},
    ],
)
def test_invalid_plate_output_retries_once(monkeypatch, updates):
    provider = Mock(return_value=json.dumps({**RESULT, **updates}))
    monkeypatch.setattr(plate_vision, "response_text", provider)
    can_send = Mock(return_value=True)
    with pytest.raises(VisionUnavailable, match="output failed validation"):
        plate_vision.recognize_plate(b"jpeg", None, model="test", api_key="test", can_send=can_send)
    assert provider.call_count == can_send.call_count == 2


def test_retry_stops_when_authorization_changes(monkeypatch):
    provider = Mock(return_value="invalid json")
    monkeypatch.setattr(plate_vision, "response_text", provider)
    with pytest.raises(VisionUnavailable, match="consent"):
        plate_vision.recognize_plate(
            b"jpeg", None, model="test", api_key="test", can_send=Mock(side_effect=[True, False])
        )
    provider.assert_called_once()


def test_failed_lookup_cannot_delete_a_photo_without_a_scoped_cleanup_row(monkeypatch, photo_store):
    connection, lookup, _, storage, provider = photo_store
    lookup.side_effect = OperationalError(2013)
    enqueue = Mock(return_value=False)
    finalize = Mock()
    monkeypatch.setattr(tools_factory, "open_mysql", lambda: nullcontext(connection))
    monkeypatch.setattr(tools_factory, "enqueue_meal_photo_cleanup", enqueue)
    monkeypatch.setattr(plate_photo, "finalize_plate_image", finalize)
    household_id, job_id, image_id = (str(uuid4()) for _ in range(3))
    tools = tools_factory.MealRecordTools(ClaimedJob(job_id, household_id, "meal_record", 1, {}))

    assert tools.check_plate_photo(image_id)["issues"] == ["check_failed"]
    assert tools.delete_plate_image(image_id)["status"] == "skipped"
    enqueue.assert_called_once_with(
        connection.cursor(), job_id=job_id, household_id=household_id, image_id=image_id, crop=None
    )
    finalize.assert_not_called()
    storage.get_object.assert_not_called()
    provider.assert_not_called()
