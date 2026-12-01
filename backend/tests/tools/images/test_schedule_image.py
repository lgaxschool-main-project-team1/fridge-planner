from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.tools.images import schedule

HOUSEHOLD = uuid4()


@pytest.fixture
def store(monkeypatch):
    calls = Mock()
    monkeypatch.setattr(schedule, "open_mysql", lambda: nullcontext("connection"))
    monkeypatch.setattr(schedule, "begin_schedule_image_deletion", calls.begin)
    monkeypatch.setattr(schedule, "finish_image_deletion", calls.finish)
    return calls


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
