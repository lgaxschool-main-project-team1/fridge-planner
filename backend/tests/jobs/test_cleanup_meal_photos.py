from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from app.jobs import cleanup_meal_photos as cleanup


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
        call(cleanup._DEFER, identity),
    ]


def test_already_removed_request_is_not_counted_again(monkeypatch):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [("job", str(uuid4()), str(uuid4()), None, "plate_after")]
    cursor.rowcount = 0
    monkeypatch.setattr(cleanup, "finalize_plate_image", Mock(return_value={"status": "finalized"}))

    assert cleanup.cleanup_meal_photos(connection, s3=Mock(), bucket="photos") == (0, 0)
