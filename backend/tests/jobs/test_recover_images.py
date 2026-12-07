from datetime import datetime
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from app.jobs.recover_images import recover_batch

IMAGE = str(uuid4())
HOUSEHOLD = str(uuid4())
PREFIX = f"images/{HOUSEHOLD}/plate_after/{IMAGE}"
ROW = (IMAGE, HOUSEHOLD, "plate_after", "finalizing", f"{PREFIX}/original", f"{PREFIX}/calendar")
CUTOFF = datetime(2026, 12, 1)


@pytest.mark.parametrize(
    ("status", "action"), [("deleting", "deleted"), ("finalizing", "finalized")]
)
def test_recovery_preserves_derivative_when_finishing_crop(status, action):
    row = (*ROW[:3], status, *ROW[4:])
    connection, s3 = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [row]
    cursor.fetchone.return_value = row

    assert recover_batch(connection, cutoff=CUTOFF, limit=1, s3=s3, bucket="test") == {
        status: 1,
        "recovered": 1,
    }
    expected = [call(Bucket="test", Key=f"{PREFIX}/original")]
    if status == "deleting":
        expected.append(call(Bucket="test", Key=f"{PREFIX}/calendar"))
    assert s3.delete_object.call_args_list == expected
    assert cursor.execute.call_args.args[1] == (action, IMAGE, HOUSEHOLD)
    connection.commit.assert_called_once()


def test_preview_and_changed_rows_do_not_delete_anything():
    connection, s3 = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [ROW]
    assert recover_batch(connection, cutoff=CUTOFF, limit=1) == {"finalizing": 1}
    connection.begin.assert_not_called()

    cursor.fetchone.return_value = None
    assert recover_batch(connection, cutoff=CUTOFF, limit=1, s3=s3, bucket="test") == {
        "finalizing": 1,
        "changed": 1,
    }
    s3.delete_object.assert_not_called()


def test_storage_failure_rolls_back_without_hiding_failed_count(caplog):
    connection, s3 = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [ROW]
    cursor.fetchone.return_value = ROW
    s3.delete_object.side_effect = OSError("private object key")

    assert recover_batch(connection, cutoff=CUTOFF, limit=1, s3=s3, bucket="test") == {
        "finalizing": 1,
        "failed": 1,
    }
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    assert f"image_id={IMAGE} exception_type=OSError" in caplog.text
    assert "private object key" not in caplog.text
