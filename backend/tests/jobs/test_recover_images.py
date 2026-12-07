from datetime import datetime
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from app.jobs.recover_images import recover_batch

IMAGE = str(uuid4())
HOUSEHOLD = str(uuid4())
PREFIX = f"images/{HOUSEHOLD}/plate_after/{IMAGE}"
ROW = (
    IMAGE,
    HOUSEHOLD,
    "plate_after",
    "finalizing",
    f"{PREFIX}/original",
    f"{PREFIX}/calendar",
    datetime(2026, 11, 30),
)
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


def test_next_batch_can_advance_past_a_failed_row():
    next_id = str(uuid4())
    next_prefix = f"images/{HOUSEHOLD}/plate_after/{next_id}"
    next_row = (
        next_id,
        HOUSEHOLD,
        "plate_after",
        "finalizing",
        f"{next_prefix}/original",
        f"{next_prefix}/calendar",
        ROW[-1],
    )
    connection, storage = Mock(), Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.side_effect = ([ROW, next_row], [next_row])
    cursor.fetchone.side_effect = (ROW, next_row)
    storage.delete_object.side_effect = (OSError("failure"), None)
    first = recover_batch(connection, cutoff=CUTOFF, limit=1, s3=storage, bucket="test")
    assert first["failed"] == 1
    timestamp, image_id = first["next_cursor"].split("|")
    assert image_id == IMAGE
    next_result = recover_batch(
        connection,
        cutoff=CUTOFF,
        limit=1,
        s3=storage,
        bucket="test",
        after=(datetime.fromisoformat(timestamp), image_id),
    )
    assert next_result == {"finalizing": 1, "recovered": 1}
    assert any(
        op.args[1] == (CUTOFF, ROW[-1], ROW[-1], IMAGE, 2) for op in cursor.execute.call_args_list
    )
