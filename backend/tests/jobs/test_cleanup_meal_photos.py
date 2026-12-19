from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from app.db import school_meals
from app.jobs import cleanup_meal_photos as cleanup


@pytest.mark.parametrize("fails", [False, True])
def test_completed_plate_cleanup_is_scoped_and_retries_on_failure(monkeypatch, fails):
    identity = (str(uuid4()), str(uuid4()), str(uuid4()))
    crop = '{"x":0.1,"y":0.1,"width":0.8,"height":0.8}'
    connection, s3 = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [(*identity, crop, "plate_after")]
    cursor.rowcount = 1
    finalize = Mock(return_value={"status": "finalized"}, side_effect=OSError if fails else None)
    monkeypatch.setattr(cleanup, "finalize_plate_image", finalize)
    monkeypatch.setattr(cleanup, "immediate_photo_s3_client", Mock(return_value=s3))
    monkeypatch.setattr(cleanup, "photo_s3_client", Mock(side_effect=AssertionError))

    result = cleanup.cleanup_meal_photos(
        connection, bucket="photos", limit=1, completed_plate_job=identity[:2]
    )

    assert result == ((0, 1) if fails else (1, 0))
    assert cursor.execute.call_args_list == [
        call(cleanup._PENDING_PLATE_JOB, (*identity[:2], 1)),
        call(cleanup._CLAIM, identity),
        call(cleanup._DEFER if fails else cleanup._REMOVE, identity),
    ]
    finalize.assert_called_once()


@pytest.mark.parametrize("raw_crop", [None, '{"width": -1}'])
def test_missing_or_invalid_crop_uses_no_crop(monkeypatch, caplog, raw_crop):
    identity = ("job", str(uuid4()), str(uuid4()))
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [(*identity, raw_crop, "plate_after")]
    cursor.rowcount = 1
    finalize = Mock(return_value={"status": "deleted"})
    monkeypatch.setattr(cleanup, "finalize_plate_image", finalize)

    assert cleanup.cleanup_meal_photos(connection, s3=Mock(), bucket="photos", limit=1) == (1, 0)
    assert finalize.call_args.kwargs["crop"] is None
    assert ("Invalid meal photo crop" in caplog.text) is (raw_crop is not None)
    assert cursor.execute.call_args_list == [
        call(cleanup._PENDING, (1,)),
        call(cleanup._CLAIM, identity),
        call(cleanup._REMOVE, identity),
    ]


def test_failed_request_is_deferred_and_only_selected_batch_is_attempted(monkeypatch):
    identity = ("job", str(uuid4()), str(uuid4()))
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [(*identity, None, "plate_after")]
    cursor.rowcount = 1
    finalize = Mock(side_effect=OSError)
    monkeypatch.setattr(cleanup, "finalize_plate_image", finalize)

    assert cleanup.cleanup_meal_photos(connection, s3=Mock(), bucket="photos", limit=1) == (0, 1)
    finalize.assert_called_once()
    assert cursor.execute.call_args_list == [
        call(cleanup._PENDING, (1,)),
        call(cleanup._CLAIM, identity),
        call(cleanup._DEFER, identity),
    ]


def test_request_held_by_another_runner_is_skipped(monkeypatch):
    """The timer and an immediate API run must not process the same photo at once."""
    identity = ("job", str(uuid4()), str(uuid4()))
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [(*identity, None, "plate_after")]
    cursor.rowcount = 0  # the lease update matched nothing
    finalize = Mock()
    monkeypatch.setattr(cleanup, "finalize_plate_image", finalize)

    assert cleanup.cleanup_meal_photos(connection, s3=Mock(), bucket="photos") == (0, 0)
    finalize.assert_not_called()
    assert cursor.execute.call_args_list == [
        call(cleanup._PENDING, (50,)),
        call(cleanup._CLAIM, identity),
    ]
    assert "available_at <= UTC_TIMESTAMP(6)" in cleanup._CLAIM


def test_already_removed_request_is_not_counted_again(monkeypatch):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [("job", str(uuid4()), str(uuid4()), None, "plate_after")]
    cursor.rowcount = 0
    monkeypatch.setattr(cleanup, "finalize_plate_image", Mock(return_value={"status": "finalized"}))

    assert cleanup.cleanup_meal_photos(connection, s3=Mock(), bucket="photos") == (0, 0)


@pytest.mark.parametrize("s3_fails", [False, True])
def test_schedule_cleanup_routes_to_delete_and_retries_on_failure(monkeypatch, s3_fails):
    household, image = uuid4(), uuid4()
    identity = ("job", str(household), str(image))
    connection, s3 = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [(*identity, None, "meal_schedule")]
    cursor.rowcount = 1
    delete = Mock(return_value={"deleted": True}, side_effect=OSError if s3_fails else None)
    finalize = Mock()
    monkeypatch.setattr(cleanup, "delete_schedule_image", delete)
    monkeypatch.setattr(cleanup, "finalize_plate_image", finalize)

    assert cleanup.cleanup_meal_photos(connection, s3=s3, bucket="photos") == (
        (0, 1) if s3_fails else (1, 0)
    )
    delete.assert_called_once_with(str(image), household_id=household, s3=s3, bucket="photos")
    finalize.assert_not_called()
    cursor.execute.assert_called_with(cleanup._DEFER if s3_fails else cleanup._REMOVE, identity)


@pytest.mark.parametrize("queue_fails", [False, True])
def test_retry_schedule_cleanup_updates_result_in_reservation_transaction(monkeypatch, queue_fails):
    job, household, image = uuid4(), str(uuid4()), str(uuid4())
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchone.return_value = (
        household,
        '{"reason":"schedule_unreadable","cleanup_status":"deferred",'
        f'"cleanup_pending_image_ids":["{image}"]}}',
    )
    enqueue = Mock(side_effect=OSError if queue_fails else None)
    monkeypatch.setattr(school_meals, "_enqueue_schedule_photo_cleanup", enqueue)

    if queue_fails:
        with pytest.raises(OSError):
            school_meals.retry_schedule_cleanup(connection, job)
        connection.commit.assert_not_called()
        connection.rollback.assert_called_once()
        cursor.execute.assert_called_once()
    else:
        school_meals.retry_schedule_cleanup(connection, job)
        connection.commit.assert_called_once()
        connection.rollback.assert_not_called()
        sql, params = cursor.execute.call_args.args
        assert "JSON_SET(result, '$.cleanup_status', 'queued')" in sql
        assert params == (str(job),)

    connection.begin.assert_called_once()
    assert "FOR UPDATE" in cursor.execute.call_args_list[0].args[0]
    enqueue.assert_called_once_with(cursor, str(job), household, [image])


def test_retry_schedule_cleanup_does_not_accept_a_missing_or_other_job(monkeypatch):
    connection = Mock()
    connection.cursor.return_value.fetchone.return_value = None
    enqueue = Mock()
    monkeypatch.setattr(school_meals, "_enqueue_schedule_photo_cleanup", enqueue)

    with pytest.raises(ValueError, match="No deferred"):
        school_meals.retry_schedule_cleanup(connection, uuid4())

    enqueue.assert_not_called()
    connection.rollback.assert_called_once()
